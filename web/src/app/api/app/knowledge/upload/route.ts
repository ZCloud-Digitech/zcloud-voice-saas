import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { getSession } from '@/lib/auth';
import { assertTenantAccess } from '@/lib/security';
import { detectFileType, extractText, MAX_UPLOAD_BYTES, UnsupportedDocumentError } from '@/services/knowledge/parse';
import { ingestDocument } from '@/services/knowledge/knowledge.service';

/**
 * Multipart upload: PDF, DOCX, TXT/Markdown or FAQ -> parse -> semantic chunks -> embeddings ->
 * pgvector, all tagged with the session's tenantId (never a tenantId from the request).
 */
async function POSTHandler(req: NextRequest) {
  try {
    const session = await getSession();
    if (!session?.tenantId) {
      return NextResponse.json({ success: false, error: { message: 'Unauthorized' } }, { status: 401 });
    }
    assertTenantAccess(session, session.tenantId, ['OWNER', 'ADMIN', 'MANAGER']);

    const form = await req.formData();
    const file = form.get('file');
    if (!(file instanceof File)) {
      return NextResponse.json({ success: false, error: { code: 'BAD_REQUEST', message: 'A file field is required.' } }, { status: 400 });
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      return NextResponse.json({ success: false, error: { code: 'FILE_TOO_LARGE', message: 'Maximum upload size is 10 MB.' } }, { status: 413 });
    }
    const bytes = new Uint8Array(await file.arrayBuffer());
    const declared = (form.get('type') as string | null) || null;
    const type = detectFileType(file.name, bytes, declared);
    const text = await extractText(type, bytes);
    const title = ((form.get('title') as string | null) || file.name).slice(0, 200);

    const result = await ingestDocument({ tenantId: session.tenantId, title, type, text, sizeBytes: file.size });
    const status = result.status === 'READY' ? 200 : 502;
    return NextResponse.json({ success: result.status === 'READY', data: result }, { status });
  } catch (err: any) {
    const isInput = err instanceof UnsupportedDocumentError;
    return NextResponse.json(
      { success: false, error: { code: err.code || (isInput ? 'UNSUPPORTED_DOCUMENT' : 'BAD_REQUEST'), message: err.message } },
      { status: err.statusCode || (isInput ? 415 : 400) }
    );
  }
}

export const POST = withRls(POSTHandler, 'session');
