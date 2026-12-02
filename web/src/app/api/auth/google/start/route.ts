import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { buildAuthorizationUrl, googleConfigured, newOAuthState, oauthCookieHeader } from '@/lib/google-oauth';

/** Starts "Continue with Google" for login or signup (signup can carry business name / country / timezone). */
async function GETHandler(req: NextRequest) {
  const origin = req.nextUrl.origin;
  const params = req.nextUrl.searchParams;
  const mode = params.get('mode') === 'signup' ? 'signup' : 'login';
  const back = mode === 'signup' ? '/auth/signup' : '/auth/login';
  if (!googleConfigured()) {
    return NextResponse.redirect(new URL(`${back}?error=google_not_configured`, origin), 302);
  }
  const { payload, cookie, challenge } = newOAuthState(mode, {
    businessName: params.get('businessName') || undefined,
    country: params.get('country') || undefined,
    timezone: params.get('timezone') || undefined,
  });
  const res = NextResponse.redirect(buildAuthorizationUrl(origin, payload.state, challenge), 302);
  res.headers.set('Set-Cookie', oauthCookieHeader(cookie));
  return res;
}

export const GET = withRls(GETHandler, 'system');
