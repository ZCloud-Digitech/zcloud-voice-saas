import './helpers/system-context';
import fs from 'fs';
import path from 'path';
import { NextRequest } from 'next/server';
import { db } from '../lib/db';
import { runAsSystem, runAsTenant, runInRequestContext, bindTenant } from '../lib/request-context';
import { RLS_TABLES } from '../lib/db-app-role';
import { GET as clinicInfo } from '../app/api/internal/clinic/info/route';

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

async function main() {
  console.log('🔎 Row-level security on every tenant table...\n');

  // Policies exist, are enabled and forced on all tenant tables
  const tables = await db.$queryRaw<{ name: string; rls: boolean; forced: boolean; policies: number }[]>`
    SELECT c.relname AS name, c.relrowsecurity AS rls, c.relforcerowsecurity AS forced,
           (SELECT count(*)::int FROM pg_policies p WHERE p.tablename = c.relname) AS policies
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relname = ANY(${RLS_TABLES})`;
  const missing = RLS_TABLES.filter((t) => {
    const row = tables.find((x) => x.name === t);
    return !row || !row.rls || !row.forced || row.policies < 1;
  });
  assert(missing.length === 0, `RLS enabled + forced with a policy on all ${RLS_TABLES.length} tenant tables ${missing.join(',')}`);

  const [{ role, super: isSuper, bypass }] = await db.$queryRaw<{ role: string; super: boolean; bypass: boolean }[]>`
    SELECT current_user AS role, rolsuper AS super, rolbypassrls AS bypass FROM pg_roles WHERE rolname = current_user`;
  if (isSuper || bypass) {
    console.log(`⚠️  Connected as ${role} (superuser/BYPASSRLS): behavioural RLS checks need DATABASE_URL=zcloud_app_user. Skipping them.`);
    console.log('\n🎉 RLS structure tests PASSED (behaviour not checked under a privileged role).');
    return;
  }

  const tenantA = await db.tenant.findFirstOrThrow({ where: { name: 'Apex Dental Care' } });
  const tenantB = await db.tenant.findFirstOrThrow({ where: { name: 'Metro Health Clinic' } });

  // 1. No context => nothing visible, even with no WHERE clause
  const blind = await runInRequestContext(async () => ({
    tenants: await db.tenant.count(),
    calls: await db.call.count(),
    customers: await db.customer.count(),
    transcripts: await db.callTranscript.count(),
    versions: await db.agentVersion.count(),
  }));
  assert(Object.values(blind).every((n) => n === 0), `No tenant context => zero rows everywhere ${JSON.stringify(blind)}`);

  // 2. Tenant context => only that tenant, even when the query forgets/forges its tenant filter
  const forged = await runAsTenant(tenantA.id, () => db.customer.findMany({ where: { tenantId: tenantB.id } }));
  assert(forged.length === 0, "A query for tenant B's customers inside tenant A's context returns nothing");
  const allTenants = await runAsTenant(tenantA.id, () => db.tenant.findMany());
  assert(allTenants.length === 1 && allTenants[0].id === tenantA.id, 'tenants table shows only the current tenant');
  const callTenants = await runAsTenant(tenantA.id, () => db.call.findMany({ select: { tenantId: true } }));
  assert(callTenants.every((c) => c.tenantId === tenantA.id), 'calls: only the current tenant (no WHERE clause)');
  const versions = await runAsTenant(tenantA.id, () => db.agentVersion.findMany({ select: { agent: { select: { tenantId: true } } } }));
  assert(versions.length > 0 && versions.every((v) => v.agent.tenantId === tenantA.id), 'agent_versions (child table) follow the parent agent');

  // 3. Writes into another tenant are rejected by WITH CHECK
  let blocked = false;
  try {
    await runAsTenant(tenantA.id, () =>
      db.customer.create({ data: { tenantId: tenantB.id, name: 'Smuggled', phone: `+91900${Date.now() % 1e7}` } as any })
    );
  } catch {
    blocked = true;
  }
  assert(blocked, "Tenant A's context cannot insert a row for tenant B");

  // 4. Request binding: one tenant per request
  let rebound = false;
  await runInRequestContext(async () => {
    bindTenant(tenantA.id);
    try {
      bindTenant(tenantB.id);
    } catch {
      rebound = true;
    }
  });
  assert(rebound, 'A request bound to tenant A cannot be re-bound to tenant B');

  // 5. Nested transactions keep the context and their atomicity (savepoints)
  const kept = await runAsTenant(tenantA.id, () =>
    db.$transaction(async (tx) => {
      const before = await tx.customer.count();
      try {
        await db.$transaction(async (inner) => {
          await inner.customer.create({ data: { tenantId: tenantA.id, name: 'Rollback Me', phone: '+919999900001' } as any });
          throw new Error('force rollback');
        });
      } catch {
        // expected
      }
      const after = await tx.customer.count();
      const scoped = await tx.$queryRaw<{ t: string }[]>`SELECT current_setting('app.tenant_id', true) AS t`;
      return { before, after, t: scoped[0].t };
    })
  );
  assert(kept.before === kept.after && kept.t === tenantA.id, 'Nested $transaction rolls back to its savepoint and keeps the tenant scope');

  // 6. A real worker route binds the tenant from the request and serves only that tenant
  const res = await clinicInfo(
    new NextRequest(`http://localhost/api/internal/clinic/info?tenantId=${tenantB.id}`, {
      headers: { authorization: `Bearer ${process.env.WORKER_API_SECRET}` },
    })
  );
  const body = await res.json();
  assert(res.status === 200 && JSON.stringify(body).includes('Metro') && !JSON.stringify(body).includes('Apex'), 'Worker route serves tenant B data only');

  // 7. System context is explicit and sees everything
  const everyone = await runAsSystem(() => db.tenant.count());
  assert(everyone >= 2, 'runAsSystem sees all tenants (only used for login, admin, routing, job listing)');

  console.log('\n🎉 All row-level security tests PASSED!');
}

main()
  .catch((e) => {
    console.error('Fatal test error:', e);
    process.exit(1);
  })
  .finally(() => db.$disconnect());
