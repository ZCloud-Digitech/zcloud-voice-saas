import { withRls } from '@/lib/with-rls';
import { NextResponse } from 'next/server';
import { db } from '@/lib/db';

async function GETHandler() {
  const plans = await db.plan.findMany({
    orderBy: { priceMonthly: 'asc' },
  });
  return NextResponse.json({ success: true, data: { plans } });
}

export const GET = withRls(GETHandler, 'system');
