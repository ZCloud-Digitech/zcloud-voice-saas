import { createHash, randomBytes } from 'crypto';
import jwt from 'jsonwebtoken';

/**
 * Google OAuth 2.0 / OpenID Connect (authorization code flow with PKCE + state).
 * No SDK: two HTTPS calls to Google (token exchange, userinfo), injectable for tests.
 *
 * Env: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and APP_URL (or GOOGLE_REDIRECT_URI).
 * Register the redirect URI <APP_URL>/api/auth/google/callback in Google Cloud Console.
 */

export const OAUTH_COOKIE = 'zca_google_oauth';
const STATE_TTL_SECONDS = 600;

export interface GoogleProfile {
  sub: string;
  email: string;
  email_verified: boolean;
  name?: string;
  given_name?: string;
  picture?: string;
}

export interface OAuthStatePayload {
  state: string;
  verifier: string;
  mode: 'login' | 'signup';
  businessName?: string;
  country?: string;
  timezone?: string;
}

export function googleConfigured(): boolean {
  return Boolean(process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET);
}

export function redirectUri(requestOrigin: string): string {
  if (process.env.GOOGLE_REDIRECT_URI) return process.env.GOOGLE_REDIRECT_URI;
  const base = (process.env.APP_URL || requestOrigin).replace(/\/+$/, '');
  return `${base}/api/auth/google/callback`;
}

function stateSecret(): string {
  const secret = process.env.JWT_SECRET;
  if (process.env.NODE_ENV === 'production' && (!secret || secret.length < 32)) {
    throw new Error('JWT_SECRET must be configured for Google sign-in.');
  }
  return `${secret || 'zcallagent_super_secure_jwt_session_signing_key_2026_x89'}:google-oauth-state`;
}

export function newOAuthState(
  mode: 'login' | 'signup',
  prefs: { businessName?: string; country?: string; timezone?: string }
): { payload: OAuthStatePayload; cookie: string; challenge: string } {
  const payload: OAuthStatePayload = {
    state: randomBytes(24).toString('base64url'),
    verifier: randomBytes(48).toString('base64url'),
    mode,
    businessName: prefs.businessName?.slice(0, 120) || undefined,
    country: prefs.country?.slice(0, 2).toUpperCase() || undefined,
    timezone: prefs.timezone?.slice(0, 64) || undefined,
  };
  const cookie = jwt.sign(payload, stateSecret(), { expiresIn: STATE_TTL_SECONDS });
  const challenge = createHash('sha256').update(payload.verifier).digest('base64url');
  return { payload, cookie, challenge };
}

export function readOAuthState(cookie: string | undefined): OAuthStatePayload | null {
  if (!cookie) return null;
  try {
    return jwt.verify(cookie, stateSecret()) as OAuthStatePayload;
  } catch {
    return null;
  }
}

export function oauthCookieHeader(value: string, maxAge = STATE_TTL_SECONDS): string {
  const secure = process.env.NODE_ENV === 'production' ? '; Secure' : '';
  // Lax so the cookie comes back on Google's top-level redirect to our callback.
  return `${OAUTH_COOKIE}=${value}; Path=/api/auth/google; HttpOnly; SameSite=Lax; Max-Age=${maxAge}${secure}`;
}

export function buildAuthorizationUrl(origin: string, state: string, challenge: string): string {
  const params = new URLSearchParams({
    client_id: process.env.GOOGLE_CLIENT_ID || '',
    redirect_uri: redirectUri(origin),
    response_type: 'code',
    scope: 'openid email profile',
    state,
    code_challenge: challenge,
    code_challenge_method: 'S256',
    prompt: 'select_account',
  });
  return `https://accounts.google.com/o/oauth2/v2/auth?${params.toString()}`;
}

async function exchangeCode(code: string, verifier: string, origin: string): Promise<{ access_token: string }> {
  const res = await fetch('https://oauth2.googleapis.com/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      code,
      code_verifier: verifier,
      client_id: process.env.GOOGLE_CLIENT_ID || '',
      client_secret: process.env.GOOGLE_CLIENT_SECRET || '',
      redirect_uri: redirectUri(origin),
      grant_type: 'authorization_code',
    }),
    signal: AbortSignal.timeout(10000),
  });
  const body: any = await res.json().catch(() => ({}));
  if (!res.ok || !body.access_token) throw new Error(`Google token exchange failed (${res.status})`);
  return body;
}

async function fetchUserInfo(accessToken: string): Promise<GoogleProfile> {
  const res = await fetch('https://openidconnect.googleapis.com/v1/userinfo', {
    headers: { Authorization: `Bearer ${accessToken}` },
    signal: AbortSignal.timeout(10000),
  });
  const body: any = await res.json().catch(() => ({}));
  if (!res.ok || !body.sub || !body.email) throw new Error(`Google userinfo failed (${res.status})`);
  return {
    sub: String(body.sub),
    email: String(body.email),
    email_verified: body.email_verified === true || body.email_verified === 'true',
    name: body.name,
    given_name: body.given_name,
    picture: body.picture,
  };
}

/** Injectable for tests (no network). */
export const googleDeps = { exchangeCode, fetchUserInfo };
