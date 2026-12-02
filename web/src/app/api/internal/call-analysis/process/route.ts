import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { timingSafeEqual } from 'crypto';
import { processPendingCallAnalyses } from '@/services/call-analysis.service';

function workerAuthorized(req: NextRequest): boolean {
  const header = req.headers.get('authorization') || '';
  const token = header.startsWith('Bearer ') ? header.slice(7).trim() : '';
  const expected = process.env.WORKER_API_SECRET || '';
  const a = Buffer.from(token);
  const b = Buffer.from(expected);
  return Boolean(expected) && a.length === b.length && timingSafeEqual(a, b);
}

/**
 * Drains queued / failed post-call analysis jobs (max 3 attempts each).
 * Call it from a scheduler (e.g. every minute) so jobs survive restarts.
 */
async function POSTHandler(req: NextRequest) {
  if (!workerAuthorized(req)) {
    return NextResponse.json({ success: false, error: { code: 'UNAUTHORIZED', message: 'Invalid or missing worker API secret.' } }, { status: 401 });
  }
  const body = await req.json().catch(() => ({}));
  const limit = Math.min(Math.max(Number(body?.limit) || 10, 1), 50);
  const results = await processPendingCallAnalyses(limit);
  return NextResponse.json({ success: true, data: { processed: Object.keys(results).length, results } });
}

export const POST = withRls(POSTHandler, 'none');
