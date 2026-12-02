import { randomUUID } from 'crypto';
import { db } from '@/lib/db';
import { withTenant } from '@/lib/tenant-db';
import { chunkText } from './chunk';
import { embedTexts, toVectorLiteral } from './embeddings';

/**
 * Tenant-isolated RAG store and hybrid retrieval.
 * Isolation is enforced twice: every statement filters by tenantId AND runs inside
 * withTenant(), where the knowledge_chunks row-level security policy applies.
 */

export interface IngestInput {
  tenantId: string;
  title: string;
  type: string;
  text: string;
  sizeBytes?: number;
}

export interface IngestResult {
  documentId: string;
  status: 'READY' | 'FAILED';
  chunkCount: number;
  error?: string;
}

export async function ingestDocument(input: IngestInput): Promise<IngestResult> {
  const { tenantId, title, type, text } = input;
  const doc = await db.knowledgeDocument.create({
    data: {
      tenantId,
      title: title.trim() || 'Untitled document',
      type,
      sizeBytes: input.sizeBytes ?? Buffer.byteLength(text, 'utf8'),
      status: 'PROCESSING',
      content: text,
      chunkCount: 0,
    },
  });
  return indexDocument(tenantId, doc.id, doc.title, text);
}

export async function indexDocument(tenantId: string, documentId: string, title: string, text: string): Promise<IngestResult> {
  try {
    const chunks = chunkText(text);
    if (chunks.length === 0) throw new Error('Document produced no text chunks.');
    // The title is embedded with every chunk so short chunks keep their topic.
    const vectors = await embedTexts(tenantId, chunks.map((c) => `${title}\n${c}`), 'RETRIEVAL_DOCUMENT');

    const ids = chunks.map(() => randomUUID());
    const indexes = chunks.map((_, i) => i);
    const vecLiterals = vectors.map(toVectorLiteral);
    const tsvSource = chunks.map((c) => `${title} ${c}`);

    await withTenant(tenantId, async (tx) => {
      await tx.$executeRaw`DELETE FROM knowledge_chunks WHERE "documentId" = ${documentId} AND "tenantId" = ${tenantId}`;
      await tx.$executeRaw`
        INSERT INTO knowledge_chunks (id, "tenantId", "documentId", "chunkIndex", content, embedding, tsv, "createdAt")
        SELECT u.id, ${tenantId}, ${documentId}, u.idx, u.content, u.vec::vector, to_tsvector('simple', u.tsv_src), now()
        FROM unnest(${ids}::text[], ${indexes}::int[], ${chunks}::text[], ${vecLiterals}::text[], ${tsvSource}::text[])
          AS u(id, idx, content, vec, tsv_src)`;
    });

    await db.knowledgeDocument.update({
      where: { id: documentId },
      data: { status: 'READY', chunkCount: chunks.length, lastIndexedAt: new Date() },
    });
    return { documentId, status: 'READY', chunkCount: chunks.length };
  } catch (err: any) {
    await db.knowledgeDocument.update({
      where: { id: documentId },
      data: { status: 'FAILED', chunkCount: 0 },
    });
    return { documentId, status: 'FAILED', chunkCount: 0, error: err.message || 'Indexing failed' };
  }
}

// --------------------------------------------------------------------------------------
// Retrieval
// --------------------------------------------------------------------------------------

const STOPWORDS = new Set([
  'a', 'an', 'the', 'is', 'are', 'was', 'be', 'do', 'does', 'did', 'can', 'could', 'i', 'me', 'my', 'we', 'you', 'your',
  'what', 'which', 'who', 'how', 'when', 'where', 'why', 'to', 'of', 'in', 'on', 'for', 'at', 'by', 'and', 'or', 'it',
  'this', 'that', 'there', 'any', 'have', 'has', 'with', 'about', 'please', 'tell', 'know', 'want', 'need', 'enna', 'irukka',
]);

export function queryTerms(query: string): string[] {
  const tokens = (query.toLowerCase().match(/[\p{L}\p{N}]+/gu) || []).filter((t) => t.length >= 2 && !STOPWORDS.has(t));
  return Array.from(new Set(tokens)).slice(0, 16);
}

export interface RetrievedChunk {
  id: string;
  documentId: string;
  title: string;
  content: string;
  similarity: number;
  keywordCoverage: number;
  score: number;
}

export interface SearchResult {
  grounded: boolean;
  chunks: RetrievedChunk[];
}

export const MIN_VECTOR_SIMILARITY = Number(process.env.KB_MIN_SIMILARITY || 0.6);
export const MIN_KEYWORD_COVERAGE = 0.5;

/**
 * Hybrid search: pgvector cosine (top 20) + Postgres full-text (top 20), merged with
 * reciprocal rank fusion. Only chunks with real evidence are returned: vector similarity
 * >= MIN_VECTOR_SIMILARITY or at least half of the query's content words present.
 * `grounded: false` means the tenant's KB has nothing relevant.
 */
export async function searchKnowledge(tenantId: string, query: string, limit = 4): Promise<SearchResult> {
  const clean = (query || '').trim().slice(0, 500);
  if (!clean) return { grounded: false, chunks: [] };
  const terms = queryTerms(clean);
  const tsQuery = terms.length ? terms.join(' | ') : '';
  const [queryVec] = await embedTexts(tenantId, [clean], 'RETRIEVAL_QUERY');
  const lit = toVectorLiteral(queryVec);
  const take = Math.max(1, Math.min(limit, 4));

  const rows = await withTenant(tenantId, (tx) =>
    tx.$queryRaw<
      { id: string; documentId: string; title: string; content: string; similarity: number; rrf: number }[]
    >`
      WITH vec AS (
        SELECT c.id,
               1 - (c.embedding <=> ${lit}::vector) AS similarity,
               row_number() OVER (ORDER BY c.embedding <=> ${lit}::vector) AS rnk
        FROM knowledge_chunks c
        WHERE c."tenantId" = ${tenantId} AND c.embedding IS NOT NULL
        ORDER BY c.embedding <=> ${lit}::vector
        LIMIT 20
      ),
      kw AS (
        SELECT c.id,
               row_number() OVER (ORDER BY ts_rank_cd(c.tsv, to_tsquery('simple', ${tsQuery})) DESC) AS rnk
        FROM knowledge_chunks c
        WHERE ${tsQuery} <> '' AND c."tenantId" = ${tenantId} AND c.tsv @@ to_tsquery('simple', ${tsQuery})
        ORDER BY ts_rank_cd(c.tsv, to_tsquery('simple', ${tsQuery})) DESC
        LIMIT 20
      )
      SELECT c.id, c."documentId", d.title, c.content,
             COALESCE(vec.similarity, 0)::float8 AS similarity,
             (COALESCE(1.0 / (60 + vec.rnk), 0) + COALESCE(1.0 / (60 + kw.rnk), 0))::float8 AS rrf
      FROM knowledge_chunks c
      JOIN knowledge_documents d ON d.id = c."documentId" AND d."tenantId" = ${tenantId} AND d.status = 'READY'
      LEFT JOIN vec ON vec.id = c.id
      LEFT JOIN kw ON kw.id = c.id
      WHERE c."tenantId" = ${tenantId} AND (vec.id IS NOT NULL OR kw.id IS NOT NULL)
      ORDER BY rrf DESC
      LIMIT 20`
  );

  const chunks: RetrievedChunk[] = rows
    .map((r) => {
      const haystack = `${r.title} ${r.content}`.toLowerCase();
      const hits = terms.filter((t) => haystack.includes(t)).length;
      return {
        id: r.id,
        documentId: r.documentId,
        title: r.title,
        content: r.content,
        similarity: Number(r.similarity),
        keywordCoverage: terms.length ? hits / terms.length : 0,
        score: Number(r.rrf),
      };
    })
    .filter((c) => c.similarity >= MIN_VECTOR_SIMILARITY || c.keywordCoverage >= MIN_KEYWORD_COVERAGE)
    .slice(0, take);

  return { grounded: chunks.length > 0, chunks };
}
