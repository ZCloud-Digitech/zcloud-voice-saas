import './helpers/system-context';
import fs from 'fs';
import path from 'path';
import JSZip from 'jszip';
import { PrismaClient } from '@prisma/client';
import { NextRequest } from 'next/server';
import { db } from '../lib/db';
import { embeddingDeps, EMBEDDING_DIMENSIONS } from '../services/knowledge/embeddings';
import { ingestDocument, searchKnowledge } from '../services/knowledge/knowledge.service';
import { chunkText } from '../services/knowledge/chunk';
import { detectFileType, extractText, UnsupportedDocumentError } from '../services/knowledge/parse';
import { POST as searchRoute } from '../app/api/internal/knowledge/search/route';

if (!process.env.WORKER_API_SECRET) {
  const envPath = path.resolve(__dirname, '../../.env');
  if (fs.existsSync(envPath)) {
    fs.readFileSync(envPath, 'utf8').split(/\r?\n/).forEach((line) => {
      const m = line.match(/^\s*([\w.-]+)\s*=\s*(.*)?\s*$/);
      if (m && !process.env[m[1]]) process.env[m[1]] = (m[2] || '').trim().replace(/^["']|["']$/g, '');
    });
  }
}

function assert(cond: unknown, msg: string) {
  if (!cond) {
    console.error(`❌ TEST FAILED: ${msg}`);
    throw new Error(`Assertion failed: ${msg}`);
  }
  console.log(`✅ TEST PASSED: ${msg}`);
}

/** Deterministic offline embedder: hashed bag of words (no network, no API key). */
function fakeEmbed(_tenantId: string, texts: string[]): Promise<number[][]> {
  return Promise.resolve(
    texts.map((t) => {
      const v = new Array(EMBEDDING_DIMENSIONS).fill(0);
      for (const w of t.toLowerCase().match(/[\p{L}\p{N}]+/gu) || []) {
        if (w.length < 3) continue;
        let h = 2166136261;
        for (const ch of w) h = Math.imul(h ^ ch.charCodeAt(0), 16777619) >>> 0;
        v[h % EMBEDDING_DIMENSIONS] += 1;
      }
      const n = Math.sqrt(v.reduce((s, x) => s + x * x, 0)) || 1;
      return v.map((x) => x / n);
    })
  );
}

/** Minimal valid one-page PDF with the given text (correct xref offsets). */
function makePdf(text: string): Uint8Array {
  const objs = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
    '',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
  ];
  const stream = `BT /F1 12 Tf 72 720 Td (${text}) Tj ET`;
  objs[3] = `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`;
  let out = '%PDF-1.4\n';
  const offsets: number[] = [];
  objs.forEach((o, i) => {
    offsets.push(out.length);
    out += `${i + 1} 0 obj\n${o}\nendobj\n`;
  });
  const xref = out.length;
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n`;
  offsets.forEach((o) => (out += `${String(o).padStart(10, '0')} 00000 n \n`));
  out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return new TextEncoder().encode(out);
}

async function makeDocx(paragraphs: string[]): Promise<Uint8Array> {
  const zip = new JSZip();
  zip.file('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>');
  zip.file('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>');
  zip.file('word/document.xml', `<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${paragraphs.map((p) => `<w:p><w:r><w:t>${p}</w:t></w:r></w:p>`).join('')}</w:body></w:document>`);
  return zip.generateAsync({ type: 'uint8array' });
}

async function main() {
  console.log('🔎 Tenant-isolated RAG tests...\n');
  embeddingDeps.embed = fakeEmbed as any;
  const tenantA = await db.tenant.findFirstOrThrow({ where: { name: 'Apex Dental Care' } });
  const tenantB = await db.tenant.findFirstOrThrow({ where: { name: 'Metro Health Clinic' } });
  const created: string[] = [];

  try {
    // ---------- Parsing & chunking
    const pdfType = detectFileType('policy.pdf', makePdf('x'));
    assert(pdfType === 'PDF', 'PDF detected by magic bytes');
    const pdfText = await extractText('PDF', makePdf('Wheelchair access is available at the side entrance'));
    assert(pdfText.includes('Wheelchair access is available'), 'PDF text extracted');
    const docx = await makeDocx(['Payment Policy', 'We accept UPI and cards. Cash is not accepted.']);
    const docxText = await extractText(detectFileType('policy.docx', docx), docx);
    assert(docxText.includes('We accept UPI and cards'), 'DOCX text extracted');
    let rejected = false;
    try {
      detectFileType('fake.pdf', new TextEncoder().encode('not really a pdf'));
    } catch (e) {
      rejected = e instanceof UnsupportedDocumentError;
    }
    assert(rejected, 'A file named .pdf without PDF magic bytes is rejected');
    const longText = Array.from({ length: 30 }, (_, i) => `Q: Question ${i}?\nAnswer ${i} is a full sentence about topic ${i}.`).join('\n\n');
    const chunks = chunkText(longText, { maxChars: 300 });
    assert(chunks.length > 3 && chunks.every((c) => c.length <= 420), 'Semantic chunker splits long FAQs into bounded chunks');
    assert(chunks.every((c) => /Q: Question \d+\?/.test(c)), 'Each chunk keeps whole FAQ question/answer units');

    // ---------- Ingestion (tenant-tagged)
    const a1 = await ingestDocument({
      tenantId: tenantA.id,
      title: 'RAGTEST Parking & Insurance',
      type: 'FAQ',
      text: 'Parking\nParking is free in the basement for all patients.\n\nInsurance\nWe accept Star Health insurance for cleanings.',
    });
    const aPdf = await ingestDocument({ tenantId: tenantA.id, title: 'RAGTEST Access', type: 'PDF', text: pdfText });
    const aDocx = await ingestDocument({ tenantId: tenantA.id, title: 'RAGTEST Payments', type: 'DOCX', text: docxText });
    const b1 = await ingestDocument({
      tenantId: tenantB.id,
      title: 'RAGTEST B Parking',
      type: 'FAQ',
      text: 'Parking\nBONLYSECRET parking costs Rs 500 per hour at Metro.',
    });
    created.push(a1.documentId, aPdf.documentId, aDocx.documentId, b1.documentId);
    assert(a1.status === 'READY' && a1.chunkCount >= 1, 'Tenant A FAQ indexed with real chunk count');
    assert(aPdf.status === 'READY' && aDocx.status === 'READY' && b1.status === 'READY', 'PDF, DOCX and tenant B docs indexed');
    const storedA = await db.knowledgeDocument.findUniqueOrThrow({ where: { id: a1.documentId } });
    assert(storedA.status === 'READY' && storedA.chunkCount === a1.chunkCount, 'Document status/chunkCount reflect the real index');

    // ---------- Retrieval isolation
    const rA = await searchKnowledge(tenantA.id, 'Is parking free?');
    assert(rA.grounded && rA.chunks.length >= 1 && rA.chunks.length <= 4, 'Tenant A parking question is grounded with <= 4 chunks');
    assert(rA.chunks.some((c) => c.content.includes('free in the basement')), "Tenant A gets its own parking answer");
    assert(!rA.chunks.some((c) => c.content.includes('BONLYSECRET')), "Tenant A never sees tenant B's chunk");
    const docIdsA = new Set((await db.knowledgeDocument.findMany({ where: { tenantId: tenantA.id }, select: { id: true } })).map((d) => d.id));
    assert(rA.chunks.every((c) => docIdsA.has(c.documentId)), 'Every returned chunk belongs to tenant A');

    const rB = await searchKnowledge(tenantB.id, 'Do you accept Star Health insurance?');
    assert(!rB.chunks.some((c) => c.content.includes('Star Health')), "Tenant B cannot retrieve tenant A's insurance chunk");
    assert(rB.grounded === false, 'Tenant B has no grounded answer for a topic only tenant A covers');

    const rNone = await searchKnowledge(tenantA.id, 'helicopter landing pad rental');
    assert(rNone.grounded === false && rNone.chunks.length === 0, 'Unrelated question is not grounded (agent must offer a callback)');

    const rPdf = await searchKnowledge(tenantA.id, 'wheelchair access entrance');
    assert(rPdf.grounded && rPdf.chunks.some((c) => c.content.includes('Wheelchair')), 'PDF content is retrievable (keyword + vector)');

    const many = await ingestDocument({
      tenantId: tenantA.id,
      title: 'RAGTEST Many',
      type: 'FAQ',
      text: Array.from({ length: 12 }, (_, i) => `Q: Appointment rule ${i}?\nAppointment rule ${i} applies to dental appointment bookings.`).join('\n\n'),
    });
    created.push(many.documentId);
    const rMany = await searchKnowledge(tenantA.id, 'appointment rule dental bookings');
    assert(rMany.chunks.length <= 4, 'Never more than 4 chunks are returned');

    // ---------- Internal route: worker auth + tenant from body
    const unauth = await searchRoute(new NextRequest('http://localhost/api/internal/knowledge/search', { method: 'POST', body: JSON.stringify({ tenantId: tenantA.id, query: 'parking' }) }));
    assert(unauth.status === 401, 'Search route rejects calls without the worker secret');
    const ok = await searchRoute(
      new NextRequest('http://localhost/api/internal/knowledge/search', {
        method: 'POST',
        headers: { authorization: `Bearer ${process.env.WORKER_API_SECRET}`, 'content-type': 'application/json' },
        body: JSON.stringify({ tenantId: tenantB.id, query: 'is parking free' }),
      })
    );
    const okBody = await ok.json();
    assert(ok.status === 200 && okBody.data.chunks.every((c: any) => !c.content.includes('basement')), 'Route search for tenant B returns only tenant B data');

    // ---------- Failed embedding => FAILED document, no fake READY
    embeddingDeps.embed = (async () => { throw new Error('embedding provider down'); }) as any;
    const failed = await ingestDocument({ tenantId: tenantA.id, title: 'RAGTEST Fail', type: 'TXT', text: 'Some text.' });
    created.push(failed.documentId);
    const failedDoc = await db.knowledgeDocument.findUniqueOrThrow({ where: { id: failed.documentId } });
    assert(failed.status === 'FAILED' && failedDoc.status === 'FAILED' && failedDoc.chunkCount === 0, 'Embedding failure marks the document FAILED with 0 chunks');
    embeddingDeps.embed = fakeEmbed as any;

    // ---------- Row-level security with a non-superuser role (superusers bypass RLS)
    const dbName = new URL(process.env.DATABASE_URL || '').pathname.slice(1);
    if (!dbName.endsWith('_test')) {
      console.log('⚠️  RLS role test skipped: only runs against a *_test database.');
    } else {
      await db.$executeRawUnsafe(`DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_rls_test') THEN CREATE ROLE rag_rls_test LOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;`);
      await db.$executeRawUnsafe('GRANT USAGE ON SCHEMA public TO rag_rls_test');
      await db.$executeRawUnsafe('GRANT SELECT, INSERT ON knowledge_chunks TO rag_rls_test');
      const url = new URL(process.env.DATABASE_URL!);
      url.username = 'rag_rls_test';
      url.password = '';
      const app = new PrismaClient({ datasourceUrl: url.toString() });
      try {
        const noTenant: any[] = await app.$queryRawUnsafe('SELECT count(*)::int AS n FROM knowledge_chunks');
        assert(noTenant[0].n === 0, 'RLS: without app.tenant_id the app role sees no chunks at all');
        const seenA: any[] = await app.$transaction(async (tx) => {
          await tx.$executeRaw`SELECT set_config('app.tenant_id', ${tenantA.id}, true)`;
          return tx.$queryRawUnsafe('SELECT DISTINCT "tenantId" FROM knowledge_chunks');
        });
        assert(seenA.length === 1 && seenA[0].tenantId === tenantA.id, 'RLS: with tenant A set, only tenant A rows are visible (no WHERE clause)');
        let blocked = false;
        try {
          await app.$transaction(async (tx) => {
            await tx.$executeRaw`SELECT set_config('app.tenant_id', ${tenantA.id}, true)`;
            await tx.$executeRaw`INSERT INTO knowledge_chunks (id, "tenantId", "documentId", "chunkIndex", content) VALUES ('rls-x', ${tenantB.id}, ${b1.documentId}, 99, 'smuggled')`;
          });
        } catch {
          blocked = true;
        }
        assert(blocked, 'RLS: a session scoped to tenant A cannot write tenant B rows');
      } finally {
        await app.$disconnect();
      }
    }
  } finally {
    await db.knowledgeDocument.deleteMany({ where: { id: { in: created } } });
  }
  console.log('\n🎉 All tenant-isolated RAG tests PASSED!');
}

main()
  .catch((e) => {
    console.error('Fatal test error:', e);
    process.exit(1);
  })
  .finally(() => db.$disconnect());
