import { Prisma } from '@prisma/client';
import { db } from '@/lib/db';

/**
 * Runs `fn` in a transaction where PostgreSQL row-level security is scoped to `tenantId`
 * (`app.tenant_id`, transaction-local). Every query on RLS tables (knowledge_chunks) must
 * go through here; queries should ALSO filter by tenantId explicitly (defence in depth).
 */
export async function withTenant<T>(
  tenantId: string,
  fn: (tx: Prisma.TransactionClient) => Promise<T>
): Promise<T> {
  if (!tenantId || !tenantId.trim()) throw new Error('withTenant requires a tenantId');
  return db.$transaction(async (tx) => {
    await tx.$executeRaw`SELECT set_config('app.tenant_id', ${tenantId}, true), set_config('app.rls_bypass', 'off', true)`;
    return fn(tx);
  });
}
