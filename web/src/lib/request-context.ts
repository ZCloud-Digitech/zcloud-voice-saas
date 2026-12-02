import { AsyncLocalStorage } from 'async_hooks';
import type { Prisma } from '@prisma/client';

/**
 * Per-request database security context, read by the RLS-aware client in src/lib/db.ts.
 *
 *   tenantId  -> every query runs with app.tenant_id = tenantId (row-level security)
 *   system    -> app.rls_bypass = 'on'; ONLY for explicit cross-tenant work (login, signup,
 *                platform admin, inbound number routing, background job listing)
 *   neither   -> no tenant data is visible (fail closed)
 */
export interface RequestContext {
  tenantId: string | null;
  system: boolean;
  /** Set while inside a scoped transaction so nested queries reuse it. */
  tx?: Prisma.TransactionClient;
}

export const requestContext = new AsyncLocalStorage<RequestContext>();

export function currentContext(): RequestContext | undefined {
  return requestContext.getStore();
}

/** Runs fn in a fresh, unscoped context (fail closed until bindTenant / runAsSystem). */
export function runInRequestContext<T>(fn: () => T): T {
  return requestContext.run({ tenantId: null, system: false }, fn);
}

export function runAsTenant<T>(tenantId: string, fn: () => T): T {
  if (!tenantId) throw new Error('runAsTenant requires a tenantId');
  return requestContext.run({ tenantId, system: false }, fn);
}

/** Cross-tenant access. Keep these blocks small and server-authoritative. */
export function runAsSystem<T>(fn: () => T): T {
  return requestContext.run({ tenantId: null, system: true }, fn);
}

/**
 * Scopes the CURRENT request to a tenant once it is known (after authentication).
 * A request can only ever be bound to one tenant.
 */
export function bindTenant(tenantId: string | null | undefined): void {
  const store = requestContext.getStore();
  if (!store || !tenantId) return;
  if (store.tenantId && store.tenantId !== tenantId) {
    throw Object.assign(new Error('Request is already bound to a different tenant.'), {
      code: 'CROSS_TENANT_CONTEXT',
      statusCode: 403,
    });
  }
  if (store.tx && !store.tenantId) {
    throw new Error('bindTenant must be called before the first database transaction of the request.');
  }
  store.tenantId = tenantId;
}
