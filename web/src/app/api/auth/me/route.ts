import { withRls } from '@/lib/with-rls';
import { NextResponse } from 'next/server';
import { getSession } from '@/lib/auth';

async function GETHandler() {
  const session = await getSession();
  if (!session) {
    return NextResponse.json({ success: false, data: null }, { status: 401 });
  }

  return NextResponse.json({ success: true, data: { session } });
}

export const GET = withRls(GETHandler, 'system');
