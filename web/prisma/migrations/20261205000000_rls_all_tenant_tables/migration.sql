-- Row-level security on every tenant-owned table.
--
-- A session sees a row only when
--   * app.tenant_id (transaction-local, set by src/lib/db.ts) equals the row's tenant, or
--   * app.rls_bypass = 'on', which the app sets ONLY inside explicit runAsSystem() blocks
--     (login, signup, platform admin, inbound phone-number routing, background job listing).
-- With neither set, nothing is visible or writable (fail closed).
-- FORCE makes the policies apply to the table owner too. Superusers / BYPASSRLS roles still
-- skip RLS, which is why the app connects as zcloud_app_user (npm run db:setup-app-role).
-- Global tables (users, platform_users, platform_settings, plans) have no tenant and no RLS.

CREATE OR REPLACE FUNCTION app_rls_allows(row_tenant text) RETURNS boolean
LANGUAGE sql STABLE AS $$
  SELECT coalesce(current_setting('app.rls_bypass', true), '') = 'on'
      OR (row_tenant IS NOT NULL AND row_tenant = nullif(current_setting('app.tenant_id', true), ''))
$$;

-- Tables with a tenantId column ---------------------------------------------------------
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'tenant_settings', 'tenant_members', 'invitations', 'tenant_subscriptions', 'usage_records',
    'agents', 'calls', 'customers', 'appointments', 'phone_numbers', 'knowledge_documents',
    'integrations', 'webhooks', 'audit_logs', 'notifications', 'clinic_profiles',
    'clinic_services', 'business_hours', 'call_analyses'
  ] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
    EXECUTE format(
      'CREATE POLICY tenant_isolation ON %I USING (app_rls_allows("tenantId")) WITH CHECK (app_rls_allows("tenantId"))', t);
  END LOOP;
END $$;

-- knowledge_chunks: same rule (replaces the tenant-only policy from 20261204) -------------
DROP POLICY IF EXISTS "knowledge_chunks_tenant_isolation" ON "knowledge_chunks";
CREATE POLICY tenant_isolation ON "knowledge_chunks"
  USING (app_rls_allows("tenantId")) WITH CHECK (app_rls_allows("tenantId"));

-- tenants: the row's own id is the tenant ----------------------------------------------
ALTER TABLE "tenants" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "tenants" FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "tenants" USING (app_rls_allows("id")) WITH CHECK (app_rls_allows("id"));

-- Child tables without tenantId: visible only through a visible parent ------------------
ALTER TABLE "agent_versions" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "agent_versions" FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "agent_versions"
  USING (EXISTS (SELECT 1 FROM "agents" a WHERE a."id" = "agent_versions"."agentId"))
  WITH CHECK (EXISTS (SELECT 1 FROM "agents" a WHERE a."id" = "agent_versions"."agentId"));

ALTER TABLE "call_transcripts" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "call_transcripts" FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "call_transcripts"
  USING (EXISTS (SELECT 1 FROM "calls" c WHERE c."id" = "call_transcripts"."callId"))
  WITH CHECK (EXISTS (SELECT 1 FROM "calls" c WHERE c."id" = "call_transcripts"."callId"));

ALTER TABLE "call_events" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "call_events" FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "call_events"
  USING (EXISTS (SELECT 1 FROM "calls" c WHERE c."id" = "call_events"."callId"))
  WITH CHECK (EXISTS (SELECT 1 FROM "calls" c WHERE c."id" = "call_events"."callId"));

ALTER TABLE "webhook_deliveries" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "webhook_deliveries" FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "webhook_deliveries"
  USING (EXISTS (SELECT 1 FROM "webhooks" w WHERE w."id" = "webhook_deliveries"."webhookId"))
  WITH CHECK (EXISTS (SELECT 1 FROM "webhooks" w WHERE w."id" = "webhook_deliveries"."webhookId"));
