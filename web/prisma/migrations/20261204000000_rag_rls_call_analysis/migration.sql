-- Post-call analysis must never invent a sentiment
ALTER TABLE "calls" ALTER COLUMN "sentiment" DROP DEFAULT;

-- Keyword half of hybrid retrieval (written together with the embedding)
ALTER TABLE "knowledge_chunks" ADD COLUMN     "tsv" tsvector;

-- Row-level security: a session only sees chunks of the tenant it set with
--   SELECT set_config('app.tenant_id', '<tenantId>', true)   (see web/src/lib/tenant-db.ts)
-- FORCE applies the policy to the table owner too. NOTE: PostgreSQL superusers and roles with
-- BYPASSRLS always bypass RLS, so production must connect as a normal (non-superuser) role.
ALTER TABLE "knowledge_chunks" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "knowledge_chunks" FORCE ROW LEVEL SECURITY;
CREATE POLICY "knowledge_chunks_tenant_isolation" ON "knowledge_chunks"
  USING ("tenantId" = current_setting('app.tenant_id', true))
  WITH CHECK ("tenantId" = current_setting('app.tenant_id', true));

-- CreateTable
CREATE TABLE "call_analyses" (
    "id" TEXT NOT NULL,
    "tenantId" TEXT NOT NULL,
    "callId" TEXT NOT NULL,
    "status" TEXT NOT NULL DEFAULT 'PENDING',
    "attempts" INTEGER NOT NULL DEFAULT 0,
    "model" TEXT,
    "leadScore" INTEGER,
    "outcome" TEXT,
    "sentiment" TEXT,
    "resultJson" TEXT,
    "error" TEXT,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,
    "completedAt" TIMESTAMP(3),

    CONSTRAINT "call_analyses_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE UNIQUE INDEX "call_analyses_callId_key" ON "call_analyses"("callId");

-- CreateIndex
CREATE INDEX "call_analyses_tenantId_status_idx" ON "call_analyses"("tenantId", "status");

-- AddForeignKey
ALTER TABLE "call_analyses" ADD CONSTRAINT "call_analyses_callId_fkey" FOREIGN KEY ("callId") REFERENCES "calls"("id") ON DELETE CASCADE ON UPDATE CASCADE;
