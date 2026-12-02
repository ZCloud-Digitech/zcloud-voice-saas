# zcloud-voice-saas

Monorepo: `web/` = Next.js control plane (Prisma, `src/app/api`, `src/services`); `worker/` = Python LiveKit voice agent (`src/zcloud_ai_telecaller`).

## 1. Strict multi-tenant isolation (non-negotiable)
- Every DB query, RAG/KB lookup and tool call MUST filter by tenant (`tenantId` in Prisma/TS, `tenant_id` in Python).
- Derive the tenant from the authenticated session or call metadata, never from untrusted body fields alone.
- The voice agent answers ONLY from the calling tenant's KB, business hours, services and config. Never use global, default or another tenant's data; if tenant data is missing, say so or hand off, do not invent defaults.
- Cache keys, indexes, logs and vector searches are tenant-scoped too. New models need a `tenantId` column plus an isolation test (`npm run test:isolation`).

## 2. Target stack (cost-optimised, 2026)
- Web: Next.js, Prisma on PostgreSQL + pgvector (schema.prisma still says `sqlite`; migrate, don't assume).
- Media: LiveKit (SIP via Plivo).
- STT: Sarvam `saaras:v3-realtime`. TTS: Sarvam `bulbul:v3`, streaming.
- LLM: Gemini 3.5 Flash-Lite by default; Gemini 3.8 Flash for tool-calling turns.
- Keep prompts short: cache the system prompt, send top 3-5 KB chunks, trim history.
- No PII (names, phones, queries) in logs. Never hard-code secrets or default passwords.

## 3. Workflow
- Before editing files, show a brief 4-bullet plan (goal, files, approach, how to verify).
- After each task run tests/builds, then commit and push verified work to `origin main`.
  - web: `cd web && npm run lint && npm run build` plus relevant `npm run test:*`
  - worker: `cd worker && uv run pytest tests`
- Never push with failing tests. Say plainly what was and wasn't verified.
