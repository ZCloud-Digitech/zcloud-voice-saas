import { NextRequest } from 'next/server';
import { bindTenant, runAsSystem, runInRequestContext } from '@/lib/request-context';
import { prismaBase } from '@/lib/db';

/**
 * Route wrapper that gives every request its own database security context.
 *
 *  'session' (default) - starts fail-closed; getSession()/assertTenantAccess() bind the tenant.
 *  'request'           - worker routes: tenantId from ?tenantId= or the JSON body is bound
 *                        (the handler still authenticates the worker before using it).
 *  'call'              - worker routes addressed by callId: the call's tenant is bound.
 *  'system'            - cross-tenant routes (auth, platform admin, webhooks, health, job runner).
 *  'none'              - starts fail-closed; the handler binds the tenant itself.
 */
export type RlsMode = 'session' | 'request' | 'call' | 'system' | 'none';

async function peekJson(req: NextRequest): Promise<any> {
  try {
    if (!(req.headers.get('content-type') || '').includes('application/json')) return {};
    return await req.clone().json();
  } catch {
    return {};
  }
}

export function withRls<A extends any[], R>(
  handler: (req: NextRequest, ...rest: A) => Promise<R>,
  mode: RlsMode = 'session'
): (req: NextRequest, ...rest: A) => Promise<R> {
  return (req: NextRequest, ...rest: A) => {
    if (mode === 'system') return runAsSystem(() => handler(req, ...rest));
    return runInRequestContext(async () => {
      if (mode === 'request') {
        const fromQuery = req.nextUrl?.searchParams.get('tenantId');
        const tenantId = (fromQuery || (await peekJson(req))?.tenantId || '').toString().trim();
        if (tenantId) bindTenant(tenantId);
      } else if (mode === 'call') {
        const callId = ((await peekJson(req))?.callId || '').toString().trim();
        if (callId) {
          // Server-side lookup of the call's owner (bypass only for this single read).
          const call = await prismaBase.$transaction(async (tx) => {
            await tx.$executeRaw`SELECT set_config('app.rls_bypass', 'on', true)`;
            return tx.call.findUnique({ where: { id: callId }, select: { tenantId: true } });
          });
          if (call) bindTenant(call.tenantId);
        }
      }
      return handler(req, ...rest);
    });
  };
}
