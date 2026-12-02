import { PrismaClient } from '@prisma/client';
import { currentContext, requestContext, RequestContext } from '@/lib/request-context';

/**
 * Row-level-security-aware Prisma client.
 *
 * `db` keeps the PrismaClient API, but every query runs inside a transaction that first sets
 *   app.tenant_id   (the request's tenant, see bindTenant / runAsTenant)
 *   app.rls_bypass  ('on' only inside runAsSystem)
 * so PostgreSQL row-level security (migration 20261205) enforces tenant isolation even if a
 * query forgets its `where: { tenantId }`. With no context nothing tenant-owned is visible.
 *
 * - Queries are lazy (like PrismaPromise), so `db.$transaction([...])` keeps working.
 * - `db.$transaction(fn)` opens one scoped transaction; nested `db.*` calls and nested
 *   `$transaction` reuse it (nested ones via SAVEPOINT, preserving their atomicity).
 */

const globalForPrisma = globalThis as unknown as { prismaBase: PrismaClient | undefined };

export const prismaBase: PrismaClient =
  globalForPrisma.prismaBase ??
  new PrismaClient({
    log: process.env.NODE_ENV === 'development' ? ['warn', 'error'] : ['error'],
  });
if (process.env.NODE_ENV !== 'production') globalForPrisma.prismaBase = prismaBase;

const TX_OPTIONS = { maxWait: 10_000, timeout: 60_000 };
const LAZY = Symbol('zcloud.lazyQuery');
type Runner<T = any> = (client: any) => Promise<T>;
let savepointSeq = 0;

async function applyContext(tx: any, ctx: RequestContext | undefined) {
  await tx.$executeRaw`SELECT set_config('app.tenant_id', ${ctx?.tenantId ?? ''}, true), set_config('app.rls_bypass', ${ctx?.system ? 'on' : 'off'}, true)`;
}

/** Runs `work` with the context applied: reuses the open transaction or opens a scoped one. */
function runScoped<T>(ctx: RequestContext | undefined, work: Runner<T>): Promise<T> {
  if (ctx?.tx) return work(ctx.tx);
  return prismaBase.$transaction(async (tx) => {
    await applyContext(tx, ctx);
    const inner: RequestContext = { tenantId: ctx?.tenantId ?? null, system: ctx?.system ?? false, tx };
    return requestContext.run(inner, () => work(tx));
  }, TX_OPTIONS);
}

function lazyQuery<T>(run: Runner<T>) {
  const ctx = currentContext(); // captured where the query is built
  let promise: Promise<T> | undefined;
  const start = () => (promise ??= runScoped(ctx, run));
  return {
    [LAZY]: run,
    then: (onOk?: any, onErr?: any) => start().then(onOk, onErr),
    catch: (onErr?: any) => start().catch(onErr),
    finally: (fn?: any) => start().finally(fn),
    [Symbol.toStringTag]: 'PrismaPromise',
  };
}

async function transaction(arg: any, options?: any): Promise<any> {
  const ctx = currentContext();

  // Array form: run the lazy queries sequentially in one scoped transaction.
  if (Array.isArray(arg)) {
    const items = arg.map((item: any) => {
      if (!item || typeof item[LAZY] !== 'function') {
        throw new Error('db.$transaction([...]) only accepts queries created from db.*');
      }
      return item[LAZY] as Runner;
    });
    const all: Runner<any[]> = async (client) => {
      const out = [];
      for (const run of items) out.push(await run(client));
      return out;
    };
    return runScoped(ctx, all);
  }

  // Interactive form inside an open transaction: nested unit via SAVEPOINT.
  if (ctx?.tx) {
    const tx: any = ctx.tx;
    const name = `zc_sp_${++savepointSeq}`;
    await tx.$executeRawUnsafe(`SAVEPOINT ${name}`);
    try {
      const result = await arg(tx);
      await tx.$executeRawUnsafe(`RELEASE SAVEPOINT ${name}`);
      return result;
    } catch (err) {
      await tx.$executeRawUnsafe(`ROLLBACK TO SAVEPOINT ${name}`);
      throw err;
    }
  }

  return prismaBase.$transaction(async (tx) => {
    await applyContext(tx, ctx);
    const inner: RequestContext = { tenantId: ctx?.tenantId ?? null, system: ctx?.system ?? false, tx };
    return requestContext.run(inner, () => arg(tx));
  }, { ...TX_OPTIONS, ...(options || {}) });
}

const RAW_METHODS = new Set(['$queryRaw', '$executeRaw', '$queryRawUnsafe', '$executeRawUnsafe']);
const delegateCache = new Map<string, any>();

function modelDelegate(model: string) {
  let proxy = delegateCache.get(model);
  if (!proxy) {
    proxy = new Proxy(
      {},
      {
        get: (_t, method) => {
          if (typeof method !== 'string') return undefined;
          return (...args: any[]) => lazyQuery((client) => client[model][method](...args));
        },
      }
    );
    delegateCache.set(model, proxy);
  }
  return proxy;
}

export const db: PrismaClient = new Proxy(prismaBase, {
  get(target, prop, receiver) {
    if (prop === '$transaction') return transaction;
    if (typeof prop === 'string' && RAW_METHODS.has(prop)) {
      return (...args: any[]) => lazyQuery((client) => client[prop](...args));
    }
    if (typeof prop === 'string' && !prop.startsWith('$') && !prop.startsWith('_')) {
      const value = (target as any)[prop];
      if (value && typeof value === 'object' && typeof value.findMany === 'function') return modelDelegate(prop);
    }
    return Reflect.get(target, prop, receiver);
  },
}) as PrismaClient;
