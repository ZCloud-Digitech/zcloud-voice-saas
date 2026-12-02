import { db } from '@/lib/db';
import { decryptSecret } from '@/lib/encryption';

export const EMBEDDING_MODEL = 'gemini-embedding-001';
export const EMBEDDING_DIMENSIONS = 768; // must match vector(768) in schema.prisma

export type EmbeddingTask = 'RETRIEVAL_DOCUMENT' | 'RETRIEVAL_QUERY';

export class EmbeddingConfigError extends Error {
  code = 'EMBEDDING_NOT_CONFIGURED';
}

/** Tenant BYOK Gemini key if connected, else the platform GEMINI_API_KEY. */
export async function resolveGeminiKey(tenantId: string): Promise<string> {
  const byok = await db.integration.findFirst({
    where: { tenantId, provider: 'BYOK_GEMINI', status: 'CONNECTED' },
    select: { credentialsEncrypted: true },
  });
  const tenantKey = byok?.credentialsEncrypted ? decryptSecret(byok.credentialsEncrypted) : null;
  const key = tenantKey || process.env.GEMINI_API_KEY || process.env.GOOGLE_API_KEY;
  if (!key) throw new EmbeddingConfigError('No Gemini API key configured (tenant BYOK or GEMINI_API_KEY).');
  return key;
}

function normalize(vec: number[]): number[] {
  const norm = Math.sqrt(vec.reduce((s, v) => s + v * v, 0)) || 1;
  return vec.map((v) => v / norm);
}

async function geminiEmbed(tenantId: string, texts: string[], task: EmbeddingTask): Promise<number[][]> {
  const key = await resolveGeminiKey(tenantId);
  const out: number[][] = [];
  for (let i = 0; i < texts.length; i += 100) {
    const batch = texts.slice(i, i + 100);
    const res = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/${EMBEDDING_MODEL}:batchEmbedContents`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'x-goog-api-key': key },
        body: JSON.stringify({
          requests: batch.map((text) => ({
            model: `models/${EMBEDDING_MODEL}`,
            content: { parts: [{ text }] },
            taskType: task,
            outputDimensionality: EMBEDDING_DIMENSIONS,
          })),
        }),
        signal: AbortSignal.timeout(20000),
      }
    );
    if (!res.ok) {
      const detail = await res.text().catch(() => '');
      throw new Error(`Gemini embedding failed (HTTP ${res.status}) ${detail.slice(0, 200)}`);
    }
    const json: any = await res.json();
    const vectors: number[][] = (json.embeddings || []).map((e: any) => e.values);
    if (vectors.length !== batch.length || vectors.some((v) => !Array.isArray(v) || v.length !== EMBEDDING_DIMENSIONS)) {
      throw new Error('Gemini embedding response did not contain one 768-dim vector per input.');
    }
    out.push(...vectors.map(normalize)); // reduced-dimension Gemini embeddings must be normalised
  }
  return out;
}

/** Injectable for tests (no network). */
export const embeddingDeps = {
  embed: geminiEmbed as (tenantId: string, texts: string[], task: EmbeddingTask) => Promise<number[][]>,
};

export function embedTexts(tenantId: string, texts: string[], task: EmbeddingTask): Promise<number[][]> {
  return embeddingDeps.embed(tenantId, texts, task);
}

export function toVectorLiteral(vec: number[]): string {
  return `[${vec.map((v) => (Number.isFinite(v) ? v.toFixed(7) : '0')).join(',')}]`;
}
