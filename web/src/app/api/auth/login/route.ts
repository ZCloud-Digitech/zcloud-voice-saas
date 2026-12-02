import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { db } from '@/lib/db';
import { verifyPassword, signSessionToken, createSessionCookieHeader } from '@/lib/auth';
import { recordAuditLog } from '@/services/audit.service';
import { tenantSessionForUser } from '@/services/tenant-provisioning.service';

/**
 * Public customer login (tenant users only). Platform administrators sign in at the
 * separate HQ portal (/hq-admin/login); their credentials are rejected here with the
 * same generic error as any wrong password, so this page reveals nothing about admins.
 */
async function POSTHandler(req: NextRequest) {
  try {
    const { email, password } = await req.json();
    if (!email || !password) {
      return NextResponse.json(
        { success: false, error: { code: 'INVALID_CREDENTIALS', message: 'Email and password are required.' } },
        { status: 400 }
      );
    }
    const normalizedEmail = String(email).trim().toLowerCase();
    const invalid = () =>
      NextResponse.json({ success: false, error: { code: 'INVALID_CREDENTIALS', message: 'Invalid email or password.' } }, { status: 401 });

    const user = await db.user.findUnique({ where: { email: normalizedEmail } });
    if (!user || !(await verifyPassword(String(password), user.passwordHash))) return invalid();

    const session = await tenantSessionForUser(user.id);
    if (!session) {
      return NextResponse.json(
        { success: false, error: { code: 'NO_TENANT_ASSIGNED', message: 'This account does not belong to an active organization.' } },
        { status: 403 }
      );
    }

    await recordAuditLog({
      tenantId: session.tenantId,
      actorId: user.id,
      actorEmail: user.email,
      actorType: 'TENANT_MEMBER',
      action: 'TENANT_LOGIN_SUCCESS',
      resource: 'auth',
    });

    const res = NextResponse.json({ success: true, data: { session, redirectUrl: '/app' } });
    res.headers.set('Set-Cookie', createSessionCookieHeader(signSessionToken(session)));
    return res;
  } catch (error: any) {
    console.error('Login error:', error);
    return NextResponse.json({ success: false, error: { code: 'SERVER_ERROR', message: 'Internal server error.' } }, { status: 500 });
  }
}

export const POST = withRls(POSTHandler, 'system');
