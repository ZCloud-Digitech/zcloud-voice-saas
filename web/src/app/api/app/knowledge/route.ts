import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { getSession } from '@/lib/auth';
import { assertTenantAccess } from '@/lib/security';
import { db } from '@/lib/db';
import { ingestDocument } from '@/services/knowledge/knowledge.service';

async function GETHandler() {
  try {
    const session = await getSession();
    if (!session?.tenantId) {
      return NextResponse.json({ success: false, error: { message: 'Unauthorized' } }, { status: 401 });
    }
    assertTenantAccess(session, session.tenantId);

    const documents = await db.knowledgeDocument.findMany({
      where: { tenantId: session.tenantId },
      orderBy: { createdAt: 'desc' },
    });

    return NextResponse.json({ success: true, data: { documents } });
  } catch (err: any) {
    return NextResponse.json(
      { success: false, error: { code: err.code || 'UNAUTHORIZED', message: err.message } },
      { status: err.statusCode || 403 }
    );
  }
}

async function POSTHandler(req: NextRequest) {
  try {
    const session = await getSession();
    if (!session?.tenantId) {
      return NextResponse.json({ success: false, error: { message: 'Unauthorized' } }, { status: 401 });
    }
    assertTenantAccess(session, session.tenantId, ['OWNER', 'ADMIN', 'MANAGER']);

    const { title, type, content } = await req.json();
    const text = typeof content === 'string' ? content.trim() : '';
    if (!text) {
      return NextResponse.json({ success: false, error: { code: 'BAD_REQUEST', message: 'content is required.' } }, { status: 400 });
    }
    const allowed = ['FAQ', 'TXT', 'MARKDOWN'];
    const result = await ingestDocument({
      tenantId: session.tenantId,
      title: typeof title === 'string' ? title : 'Untitled document',
      type: allowed.includes(type) ? type : 'TXT',
      text,
    });
    const doc = await db.knowledgeDocument.findUnique({ where: { id: result.documentId } });
    return NextResponse.json(
      { success: result.status === 'READY', data: { document: doc, ...result } },
      { status: result.status === 'READY' ? 200 : 502 }
    );
  } catch (err: any) {
    return NextResponse.json(
      { success: false, error: { code: err.code || 'BAD_REQUEST', message: err.message } },
      { status: err.statusCode || 400 }
    );
  }
}

export const GET = withRls(GETHandler, 'session');
export const POST = withRls(POSTHandler, 'session');
