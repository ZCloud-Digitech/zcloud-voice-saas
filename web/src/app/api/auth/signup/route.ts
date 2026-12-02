import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { signSessionToken, createSessionCookieHeader } from '@/lib/auth';
import { provisionTenant, ProvisioningError } from '@/services/tenant-provisioning.service';

/**
 * Public self-serve signup: Business Name, Country/Timezone (default India / Asia/Kolkata),
 * Email, Password. Provisions an isolated Tenant + OWNER user + default voice agent in one
 * transaction, then signs the new owner in.
 */
async function POSTHandler(req: NextRequest) {
  let body: any;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ success: false, error: { code: 'BAD_REQUEST', message: 'Invalid JSON payload.' } }, { status: 400 });
  }
  try {
    const result = await provisionTenant({
      businessName: String(body?.businessName || ''),
      email: String(body?.email || ''),
      ownerName: body?.name ? String(body.name) : undefined,
      password: String(body?.password || ''),
      country: body?.country ? String(body.country) : undefined,
      timezone: body?.timezone ? String(body.timezone) : undefined,
    });
    const res = NextResponse.json({ success: true, data: { session: result.session, redirectUrl: '/app' } });
    res.headers.set('Set-Cookie', createSessionCookieHeader(signSessionToken(result.session)));
    return res;
  } catch (err: any) {
    if (err instanceof ProvisioningError) {
      return NextResponse.json({ success: false, error: { code: err.code, message: err.message } }, { status: err.statusCode });
    }
    console.error('Signup error:', err);
    return NextResponse.json(
      { success: false, error: { code: 'SERVER_ERROR', message: 'An error occurred during account creation.' } },
      { status: 500 }
    );
  }
}

export const POST = withRls(POSTHandler, 'system');
