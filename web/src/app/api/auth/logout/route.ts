import { withRls } from '@/lib/with-rls';
import { NextResponse } from 'next/server';
import { clearSessionCookieHeader } from '@/lib/auth';

async function POSTHandler() {
  const res = NextResponse.json({ success: true });
  res.headers.set('Set-Cookie', clearSessionCookieHeader());
  return res;
}

export const POST = withRls(POSTHandler, 'system');
