import { PrismaClient } from '@prisma/client';

/**
 * Least-privilege PostgreSQL role for the running application.
 *
 * PostgreSQL superusers and roles with BYPASSRLS ignore row-level security, and a table owner can
 * simply turn RLS off. So in production the app must connect as `zcloud_app_user`:
 *   - LOGIN, NOSUPERUSER, NOBYPASSRLS, NOCREATEDB, NOCREATEROLE, NOREPLICATION
 *   - owns nothing (cannot ALTER/DISABLE RLS), data-only grants (SELECT/INSERT/UPDATE/DELETE)
 *   - no access to _prisma_migrations
 * Migrations keep running as the owner role (MIGRATION_DATABASE_URL).
 */
export const APP_ROLE = 'zcloud_app_user';
export const RLS_TABLES = [
  'tenants', 'tenant_settings', 'tenant_members', 'invitations', 'tenant_subscriptions', 'usage_records',
  'agents', 'agent_versions', 'calls', 'call_transcripts', 'call_events', 'customers', 'appointments',
  'phone_numbers', 'knowledge_documents', 'knowledge_chunks', 'integrations', 'webhooks',
  'webhook_deliveries', 'audit_logs', 'notifications', 'clinic_profiles', 'clinic_services',
  'business_hours', 'call_analyses',
];

export async function setupAppRole(admin: PrismaClient, password: string, role = APP_ROLE): Promise<void> {
  if (!/^[a-z_][a-z0-9_]{0,62}$/.test(role)) throw new Error(`Invalid role name: ${role}`);
  if (!password || password.length < 16) throw new Error('App role password must be at least 16 characters.');

  await admin.$transaction(async (tx) => {
    // Values travel as bind parameters, then are quoted by format(%I / %L) inside PostgreSQL.
    await tx.$executeRaw`SELECT set_config('zcloud.app_role', ${role}, true), set_config('zcloud.app_pw', ${password}, true)`;
    await tx.$executeRawUnsafe(`
      DO $$
      DECLARE r text := current_setting('zcloud.app_role');
      BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
          EXECUTE format('CREATE ROLE %I LOGIN', r);
        END IF;
        EXECUTE format(
          'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT PASSWORD %L',
          r, current_setting('zcloud.app_pw'));
        EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), r);
        EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO %I', r);
        EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO %I', r);
        -- Tables created by future migrations (run by this owner role) get the same data-only grants.
        EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I', r);
        EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO %I', r);
        IF to_regclass('public._prisma_migrations') IS NOT NULL THEN
          EXECUTE format('REVOKE ALL ON TABLE public._prisma_migrations FROM %I', r);
        END IF;
      END $$;`);
  });
}

export interface RoleCheck {
  role: string;
  ok: boolean;
  problems: string[];
}

/** Verifies the CURRENT connection cannot bypass row-level security. */
export async function checkConnectionRole(client: PrismaClient): Promise<RoleCheck> {
  const [me] = await client.$queryRaw<{ role: string; super: boolean; bypass: boolean }[]>`
    SELECT current_user AS role, r.rolsuper AS super, r.rolbypassrls AS bypass
    FROM pg_roles r WHERE r.rolname = current_user`;
  const problems: string[] = [];
  if (me.super) problems.push(`${me.role} is a superuser (superusers ignore row-level security)`);
  if (me.bypass) problems.push(`${me.role} has BYPASSRLS`);
  const tables = await client.$queryRaw<{ name: string; owner: string; rls: boolean; forced: boolean }[]>`
    SELECT c.relname AS name, pg_get_userbyid(c.relowner) AS owner, c.relrowsecurity AS rls, c.relforcerowsecurity AS forced
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relname = ANY(${RLS_TABLES})`;
  for (const name of RLS_TABLES) {
    const t = tables.find((x) => x.name === name);
    if (!t) problems.push(`table ${name} not found (run migrations)`);
    else {
      if (!t.rls || !t.forced) problems.push(`row-level security is not enabled+forced on ${name}`);
      if (t.owner === me.role) problems.push(`${me.role} owns ${name} and could disable its row-level security`);
    }
  }
  return { role: me.role, ok: problems.length === 0, problems };
}
