import { NextRequest, NextResponse } from 'next/server';

/**
 * Hides the platform admin area.
 *  /admin/*      : no valid session -> redirect to /hq-admin/login; valid non-admin session -> 404
 *  /api/admin/*  : anything but a valid platform-admin session -> 404
 * The admin API handlers still check platform roles themselves (defence in depth).
 * Runs on the Edge runtime, so the HS256 session JWT is verified with Web Crypto.
 */

const COOKIE = 'zca_session';
const DEV_SECRET = 'zcallagent_super_secure_jwt_session_signing_key_2026_x89';

function secret(): string | null {
  const s = process.env.JWT_SECRET;
  if (process.env.NODE_ENV === 'production') return s && s.length >= 32 && s !== DEV_SECRET ? s : null;
  return s || DEV_SECRET;
}

function b64urlToBytes(input: string): Uint8Array<ArrayBuffer> {
  const b64 = input.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((input.length + 3) % 4);
  const bin = atob(b64);
  const out = new Uint8Array(new ArrayBuffer(bin.length));
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export async function verifySessionJwt(token: string | undefined): Promise<Record<string, any> | null> {
  const key = secret();
  if (!token || !key) return null;
  const parts = token.split('.');
  if (parts.length !== 3) return null;
  try {
    const header = JSON.parse(new TextDecoder().decode(b64urlToBytes(parts[0])));
    if (header.alg !== 'HS256') return null;
    const cryptoKey = await crypto.subtle.importKey('raw', new TextEncoder().encode(key), { name: 'HMAC', hash: 'SHA-256' }, false, ['verify']);
    const ok = await crypto.subtle.verify('HMAC', cryptoKey, b64urlToBytes(parts[2]), new TextEncoder().encode(`${parts[0]}.${parts[1]}`));
    if (!ok) return null;
    const payload = JSON.parse(new TextDecoder().decode(b64urlToBytes(parts[1])));
    if (typeof payload.exp === 'number' && payload.exp * 1000 < Date.now()) return null;
    return payload;
  } catch {
    return null;
  }
}

function notFound(): NextResponse {
  return new NextResponse('Not Found', { status: 404, headers: { 'Content-Type': 'text/plain' } });
}

export async function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;
  const session = await verifySessionJwt(req.cookies.get(COOKIE)?.value);
  const isAdmin = Boolean(session?.isPlatformUser && session?.platformRole);

  if (pathname.startsWith('/api/admin')) {
    return isAdmin ? NextResponse.next() : notFound();
  }
  if (pathname === '/admin' || pathname.startsWith('/admin/')) {
    if (isAdmin) return NextResponse.next();
    if (!session) return NextResponse.redirect(new URL('/hq-admin/login', req.url), 302);
    return notFound(); // signed-in customers never learn the admin area exists
  }
  return NextResponse.next();
}

export const config = {
  matcher: ['/admin', '/admin/:path*', '/api/admin/:path*'],
};
