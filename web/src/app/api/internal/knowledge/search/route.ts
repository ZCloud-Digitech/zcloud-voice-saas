import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { timingSafeEqual } from 'crypto';
import { db } from '@/lib/db';
import { searchKnowledge } from '@/services/knowledge/knowledge.service';

function workerAuthorized(req: NextRequest): boolean {
  const header = req.headers.get('authorization') || '';
  const token = header.startsWith('Bearer ') ? header.slice(7).trim() : '';
  const expected = process.env.WORKER_API_SECRET || '';
  const a = Buffer.from(token);
  const b = Buffer.from(expected);
  return Boolean(expected) && a.length === b.length && timingSafeEqual(a, b);
}

/**
 * Worker -> control plane grounded retrieval. Returns at most 4 chunks of the given tenant's KB.
 * The tenantId comes from the worker's server-resolved call config, never from the caller or LLM.
 */
async function POSTHandler(req: NextRequest) {
  if (!workerAuthorized(req)) {
    return NextResponse.json({ success: false, error: { code: 'UNAUTHORIZED', message: 'Invalid or missing worker API secret.' } }, { status: 401 });
  }
  let body: any;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ success: false, error: { code: 'BAD_REQUEST', message: 'Invalid JSON payload.' } }, { status: 400 });
  }
  const tenantId = typeof body?.tenantId === 'string' ? body.tenantId.trim() : '';
  const query = typeof body?.query === 'string' ? body.query.trim() : '';
  if (!tenantId || !query) {
    return NextResponse.json({ success: false, error: { code: 'BAD_REQUEST', message: 'tenantId and query are required.' } }, { status: 400 });
  }
  const tenant = await db.tenant.findUnique({ where: { id: tenantId }, select: { status: true } });
  if (!tenant) {
    return NextResponse.json({ success: false, error: { code: 'TENANT_NOT_FOUND', message: 'Tenant not found.' } }, { status: 404 });
  }
  if (tenant.status !== 'ACTIVE' && tenant.status !== 'TRIAL') {
    return NextResponse.json({ success: false, error: { code: 'TENANT_INACTIVE', message: 'Tenant is not active.' } }, { status: 403 });
  }
  try {
    const result = await searchKnowledge(tenantId, query, 4);
    return NextResponse.json({
      success: true,
      data: {
        grounded: result.grounded,
        chunks: result.chunks.map((c) => ({ id: c.id, title: c.title, content: c.content, score: c.score })),
      },
    });
  } catch (err: any) {
    return NextResponse.json({ success: false, error: { code: 'SEARCH_FAILED', message: err.message } }, { status: 502 });
  }
}

export const POST = withRls(POSTHandler, 'request');
