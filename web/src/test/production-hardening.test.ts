import './helpers/system-context';
import { PrismaClient } from '@prisma/client';
import { db } from '../lib/db';
import { withTenant } from '../lib/tenant-db';
import { APP_ROLE, checkConnectionRole, setupAppRole } from '../lib/db-app-role';
import {
  runCallAnalysisSweep,
  schedulerDeps,
  startCallAnalysisScheduler,
  stopCallAnalysisScheduler,
} from '../lib/call-analysis-scheduler';

function assert(cond: unknown, msg: string) {
  if (!cond) {
    console.error(`❌ TEST FAILED: ${msg}`);
    throw new Error(`Assertion failed: ${msg}`);
  }
  console.log(`✅ TEST PASSED: ${msg}`);
}

async function main() {
  console.log('🔎 Production hardening tests...\n');

  // ---------- Scheduler
  let calls = 0;
  schedulerDeps.process = async () => {
    calls++;
    return { job1: 'COMPLETED' };
  };
  assert((await runCallAnalysisSweep()) === 1, 'A sweep drains queued analysis jobs');
  let release: () => void = () => {};
  schedulerDeps.process = () => new Promise((r) => (release = () => r({}))) as any;
  const first = runCallAnalysisSweep();
  assert((await runCallAnalysisSweep()) === 0, 'Overlapping sweeps in one process are skipped');
  release();
  await first;

  calls = 0;
  schedulerDeps.process = async () => {
    calls++;
    return {};
  };
  assert(startCallAnalysisScheduler(40) === true, 'Scheduler starts');
  assert(startCallAnalysisScheduler(40) === false, 'Scheduler is a per-process singleton (no double timers)');
  await new Promise((r) => setTimeout(r, 170));
  stopCallAnalysisScheduler();
  assert(calls >= 2, `Scheduler fires repeatedly on its interval (fired ${calls}x)`);
  process.env.CALL_ANALYSIS_SCHEDULER = 'off';
  assert(startCallAnalysisScheduler(40) === false, 'CALL_ANALYSIS_SCHEDULER=off disables it');
  delete process.env.CALL_ANALYSIS_SCHEDULER;

  // ---------- App role
  const owner = await checkConnectionRole(db);
  assert(!owner.ok, `The owner/superuser connection is flagged as unsafe (${owner.problems.length} problem(s))`);

  const dbName = new URL(process.env.DATABASE_URL || '').pathname.slice(1);
  if (!dbName.endsWith('_test')) {
    console.log('⚠️  Role setup test skipped: only runs against a *_test database.');
    return;
  }
  const password = 'test-only-app-password-0123456789';
  await setupAppRole(db, password);
  await setupAppRole(db, password); // idempotent
  const roleRow = await db.$queryRaw<{ rolsuper: boolean; rolbypassrls: boolean; rolcreaterole: boolean }[]>`
    SELECT rolsuper, rolbypassrls, rolcreaterole FROM pg_roles WHERE rolname = ${APP_ROLE}`;
  assert(roleRow.length === 1 && !roleRow[0].rolsuper && !roleRow[0].rolbypassrls && !roleRow[0].rolcreaterole, 'zcloud_app_user is NOSUPERUSER, NOBYPASSRLS, NOCREATEROLE (idempotent setup)');

  const url = new URL(process.env.DATABASE_URL!);
  url.username = APP_ROLE;
  url.password = password;
  const app = new PrismaClient({ datasourceUrl: url.toString() });
  try {
    const check = await checkConnectionRole(app);
    assert(check.ok && check.role === APP_ROLE, 'Connecting as zcloud_app_user passes the RLS safety check');

    const tenantRow = await db.tenant.findFirstOrThrow({ where: { name: 'Apex Dental Care' } });
    const hidden = await app.tenant.findFirst({ where: { id: tenantRow.id } });
    assert(hidden === null, 'App role sees no tenant rows without a tenant context');
    const tenant = await app.$transaction(async (tx) => {
      await tx.$executeRaw`SELECT set_config('app.tenant_id', ${tenantRow.id}, true)`;
      return tx.tenant.findFirst({ where: { id: tenantRow.id } });
    });
    assert(tenant, 'App role can read its own tenant row inside the tenant context');

    const doc = await db.knowledgeDocument.create({
      data: { tenantId: tenant!.id, title: 'HARDENING doc', type: 'TXT', status: 'READY', content: 'x', chunkCount: 1 },
    });
    await withTenant(tenant!.id, (tx) =>
      tx.$executeRaw`INSERT INTO knowledge_chunks (id, "tenantId", "documentId", "chunkIndex", content) VALUES ('hardening-1', ${tenant!.id}, ${doc.id}, 0, 'secret')`
    );
    const unscoped: any[] = await app.$queryRawUnsafe(`SELECT count(*)::int AS n FROM knowledge_chunks WHERE id = 'hardening-1'`);
    assert(unscoped[0].n === 0, 'App role sees no knowledge chunks without app.tenant_id');
    const scoped: any[] = await app.$transaction(async (tx) => {
      await tx.$executeRaw`SELECT set_config('app.tenant_id', ${tenant!.id}, true)`;
      return tx.$queryRawUnsafe(`SELECT count(*)::int AS n FROM knowledge_chunks WHERE id = 'hardening-1'`);
    });
    assert(scoped[0].n === 1, 'App role sees the chunk only inside its tenant scope');

    let cannotDisable = false;
    try {
      await app.$executeRawUnsafe('ALTER TABLE knowledge_chunks DISABLE ROW LEVEL SECURITY');
    } catch {
      cannotDisable = true;
    }
    assert(cannotDisable, 'App role cannot disable row-level security');

    let noMigrations = false;
    try {
      await app.$queryRawUnsafe('SELECT count(*) FROM _prisma_migrations');
    } catch {
      noMigrations = true;
    }
    assert(noMigrations, 'App role has no access to _prisma_migrations');

    let noDdl = false;
    try {
      await app.$executeRawUnsafe('CREATE TABLE hardening_should_fail (id int)');
    } catch {
      noDdl = true;
    }
    assert(noDdl, 'App role cannot create tables (no DDL)');

    await db.knowledgeDocument.delete({ where: { id: doc.id } });
  } finally {
    await app.$disconnect();
  }
  console.log('\n🎉 All production hardening tests PASSED!');
}

main()
  .catch((e) => {
    console.error('Fatal test error:', e);
    process.exit(1);
  })
  .finally(() => db.$disconnect());
