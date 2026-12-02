import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { db } from '@/lib/db';
import { verifyPassword, signSessionToken, createSessionCookieHeader } from '@/lib/auth';
import { recordAuditLog } from '@/services/audit.service';
import { AuthSession } from '@/types';

/** Platform administrator login. Only PlatformUser accounts; tenant users are rejected. */
async function POSTHandler(req: NextRequest) {
  try {
    const { email, password } = await req.json();
    const invalid = () =>
      NextResponse.json({ success: false, error: { code: 'INVALID_CREDENTIALS', message: 'Invalid email or password.' } }, { status: 401 });
    if (!email || !password) return invalid();

    const platformUser = await db.platformUser.findUnique({ where: { email: String(email).trim().toLowerCase() } });
    if (!platformUser || !(await verifyPassword(String(password), platformUser.passwordHash))) {
      await recordAuditLog({
        actorId: 'anonymous',
        actorEmail: String(email).slice(0, 200),
        actorType: 'PLATFORM_USER',
        action: 'PLATFORM_LOGIN_FAILED',
        resource: 'auth',
        ipAddress: req.headers.get('x-forwarded-for')?.split(',')[0]?.trim() || undefined,
      });
      return invalid();
    }

    const session: AuthSession = {
      userId: platformUser.id,
      email: platformUser.email,
      name: platformUser.name,
      isPlatformUser: true,
      platformRole: platformUser.role as any,
    };
    await recordAuditLog({
      actorId: platformUser.id,
      actorEmail: platformUser.email,
      actorType: 'PLATFORM_USER',
      action: 'PLATFORM_LOGIN_SUCCESS',
      resource: 'auth',
      ipAddress: req.headers.get('x-forwarded-for')?.split(',')[0]?.trim() || undefined,
    });
    const res = NextResponse.json({ success: true, data: { session, redirectUrl: '/admin' } });
    res.headers.set('Set-Cookie', createSessionCookieHeader(signSessionToken(session)));
    return res;
  } catch (error: any) {
    console.error('HQ admin login error:', error);
    return NextResponse.json({ success: false, error: { code: 'SERVER_ERROR', message: 'Internal server error.' } }, { status: 500 });
  }
}

export const POST = withRls(POSTHandler, 'system');
