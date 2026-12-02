import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { createSessionCookieHeader, signSessionToken } from '@/lib/auth';
import { googleDeps, OAUTH_COOKIE, oauthCookieHeader, readOAuthState } from '@/lib/google-oauth';
import { completeGoogleSignIn, GoogleSignInError } from '@/services/google-signin.service';

/** Google redirects here with ?code&state. Signs the user in (or provisions a tenant) and sets the session. */
async function GETHandler(req: NextRequest) {
  const origin = req.nextUrl.origin;
  const params = req.nextUrl.searchParams;
  const saved = readOAuthState(req.cookies.get(OAUTH_COOKIE)?.value);
  const back = saved?.mode === 'signup' ? '/auth/signup' : '/auth/login';

  const fail = (code: string) => {
    const res = NextResponse.redirect(new URL(`${back}?error=${encodeURIComponent(code)}`, origin), 302);
    res.headers.append('Set-Cookie', oauthCookieHeader('', 0));
    return res;
  };

  if (params.get('error')) return fail('google_cancelled');
  const code = params.get('code');
  const state = params.get('state');
  if (!saved || !code || !state || state !== saved.state) return fail('google_state_invalid');

  try {
    const tokens = await googleDeps.exchangeCode(code, saved.verifier, origin);
    const profile = await googleDeps.fetchUserInfo(tokens.access_token);
    const { session } = await completeGoogleSignIn(profile, saved);
    const res = NextResponse.redirect(new URL('/app', origin), 302);
    res.headers.append('Set-Cookie', createSessionCookieHeader(signSessionToken(session)));
    res.headers.append('Set-Cookie', oauthCookieHeader('', 0));
    return res;
  } catch (err: any) {
    if (err instanceof GoogleSignInError) return fail(err.code.toLowerCase());
    console.error('Google sign-in failed:', err?.message || err);
    return fail('google_failed');
  }
}

export const GET = withRls(GETHandler, 'system');
