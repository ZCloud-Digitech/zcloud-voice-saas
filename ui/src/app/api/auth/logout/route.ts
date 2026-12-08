import { cookies } from 'next/headers';
import { NextRequest, NextResponse } from 'next/server';

import { OSS_TOKEN_COOKIE, OSS_USER_COOKIE, sessionCookieOptions } from '@/lib/auth/cookies';

export async function POST(request: NextRequest) {
  const cookieStore = await cookies();
  const options = sessionCookieOptions(request, 0);

  // Best effort: tell the API so the sign-out is recorded in the Auth_Analytics sheet.
  // Never blocks or fails the logout.
  const token = cookieStore.get?.(OSS_TOKEN_COOKIE)?.value;
  if (token) {
    const backend = process.env.BACKEND_URL || 'http://api:8000';
    try {
      await fetch(`${backend}/api/v1/auth/logout`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        signal: AbortSignal.timeout(2000),
      });
    } catch {
      // ignore
    }
  }

  cookieStore.set(OSS_TOKEN_COOKIE, '', options);
  cookieStore.set(OSS_USER_COOKIE, '', options);

  return NextResponse.json({ success: true });
}
