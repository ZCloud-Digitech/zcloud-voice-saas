# Z Cloud Voice (`zcloud-voice-saas`) — Principal Cloud & Voice AI Architecture Audit

**Baseline:** Commit `57edb9f` (`feat: deploy on Firebase App Hosting and Cloud Run`)  
**Date:** 2026-12-22

---

## 1. Exact Current Tech Stack

### Frontend (`ui/`)
Defined in `ui/package.json` and `ui/next.config.ts`:
- **Framework & Runtime:** Next.js `^15.3.3` (`output: 'standalone'`), React `^19.1.0`, React DOM `^19.1.0`, TypeScript `^5`
- **Styling & UI:** Tailwind CSS `^4` (`@tailwindcss/postcss` `^4`), Radix UI primitives, `shadcn-ui` `^0.9.5`, `lucide-react` `^0.505.0`, `sonner` `^2.0.5`, `next-themes` `^0.4.6`
- **Workflow Canvas & Charts:** `@xyflow/react` `^12.10.2`, `recharts` `^3.1.2`
- **State & Forms:** `zustand` `^5.0.8`, `zundo` `^2.3.0`, `react-hook-form` `^7.56.4`
- **Auth & Telemetry:** `firebase` `^13.5.0`, `@stackframe/stack` `^2.8.80`, `@sentry/nextjs` `^10.63.0`, `posthog-js` `^1.388.1`, `posthog-node` `^5.38.0`
- **API Client & Testing:** `@hey-api/openapi-ts` `^0.99.0`, `vitest` `^4.1.10`, `@testing-library/react` `^16.3.2`, `jsdom` `^29.1.1`

### Backend (`api/`)
Defined in `api/pyproject.toml` and `api/requirements.txt`:
- **Language & API:** Python `>=3.13,<3.14` (venv runs `3.13.17`), FastAPI `0.135.3`, Uvicorn `0.35.0`, `fastmcp` `4.1.8` (mounted at `/api/v1/mcp` in `api/app.py`)
- **Workflow & Builder:** `langgraph` `1.2.14`, `langchain-core` `1.6.6`, `langgraph-checkpoint` `4.2.0`
- **Observability & Auth:** `sentry-sdk[fastapi]` `2.38.0`, `langfuse` `4.14.3`, `posthog` `7.19.1`, `firebase-admin` `7.8.0`, `google-auth[requests]` `2.62.0`, `bcrypt` `5.0.0`, `PyNaCl` `1.6.2`, `cryptography<51` (pinned for `aiortc` DTLS compatibility)
- **Media:** Static `ffmpeg` / `ffprobe` (`BtbN/FFmpeg-Builds` in `api/Dockerfile`), Node `22-slim` (for `api/mcp_server/ts_validator`)

### Voice AI Pipeline, WebRTC/WebSocket & Telephony
- **Pipeline Engine:** Local `pipecat/` git submodule (`pipecat-ai`, `pipecat/pyproject.toml`) installed in `api/Dockerfile` with extras `[cartesia,deepgram,openai,elevenlabs,groq,google,azure,sarvam,soundfile,silero,webrtc,speechmatics,openrouter,camb,mcp,inworld,smallest,aws-nova-sonic]` plus `opencv-python-headless`. Uses `SileroVADAnalyzer` and `LocalSmartTurnAnalyzerV3` in `api/services/pipecat/run_pipeline.py`.
- **WebRTC & WebSocket:**
  - Browser calls use `SmallWebRTCConnection` (`aiortc`) with WebSocket signaling at `/api/v1/ws/...` (`api/routes/webrtc_signaling.py`) and client hook `ui/src/app/workflow/[workflowId]/run/[runId]/hooks/useWebSocketRTC.tsx`.
  - Telephony media streams use `/api/v1/telephony/ws/{workflow_id}/{organization_id}/{workflow_run_id}` with optional HMAC token verification (`TELEPHONY_WS_TOKEN_SECRET`, `TELEPHONY_WS_TOKEN_ENFORCE`).
- **STT / LLM / TTS / Realtime Providers (`api/services/configuration/registry.py`, `api/services/pipecat/service_factory.py`):**
  - **Wired:** `openai`, `google`, `google_vertex`, `groq`, `openrouter`, `aws_bedrock`, `azure`, `azure_speech`, `deepgram` (incl. Flux), `cartesia`, `elevenlabs`, `sarvam`, `speechmatics`, `assemblyai`, `gladia`, `smallest`, `soniox`, `inworld`, `rime`, `minimax`, `murf`, `speechify`, `camb`, `huggingface`, `atlascloud`, `hopper`, `speaches`, and `dograh` (Dograh MPS proxy when `MPS_API_URL` is set).
  - **Disabled/Commented out:** `NEUPHONIC` is commented out in `ServiceProviders`.
  - **Zero-Downtime Failover & Demo Studio:** `api/constants.py` wires `FALLBACK_GEMINI_API_KEY`, `FALLBACK_OPENAI_API_KEY`, `FALLBACK_DEEPGRAM_API_KEY`, `FALLBACK_CARTESIA_API_KEY`, and `DEMO_SARVAM_API_KEY`.
- **Telephony Providers (`api/services/telephony/providers/__init__.py`):**
  - **All 9 providers are wired:** `ari`, `cloudonix`, `exotel`, `plivo`, `telnyx`, `twilio`, `vobiz`, `vonage`, `whatsapp`.
  - **Partial / NotImplemented gaps:** `exotel`, `vobiz`, and `vonage` raise `NotImplementedError` on `transfer_call` (warm/cold call transfers are unsupported on those three). `whatsapp` raises `NotImplementedError` for media WebSockets (uses webhook/WebRTC).

### Database, Cache & Object Storage
- **Database:** PostgreSQL via `sqlalchemy[asyncio]==2.0.43`, `asyncpg==0.30.0`, `alembic==1.16.5`, and `pgvector==0.4.2` (`api/db/base_client.py`, `api/db/db_client.py`). **No SQLite or Firestore is used.**
- **Cache & Queue:** Redis (`redis==5.3.1`) + ARQ (`arq==0.26.3`) for background jobs, sliding-window rate limiting (`api/services/security/rate_limit.py`), cross-worker pub/sub (`WorkerSyncManager` in `api/app.py`), and Demo Studio ephemeral sessions.
- **Object Storage:** Abstracted in `api/services/storage.py`:
  - `MinioFileSystem` (`minio==7.2.16`) in `api/services/filesystem/minio.py`.
  - `S3FileSystem` (`aioboto3==15.1.0`) in `api/services/filesystem/s3.py`. When `FIREBASE_STORAGE_BUCKET` + `AWS_ACCESS_KEY_ID` are set (and `ENABLE_AWS_S3` & `MINIO_ENDPOINT` are unset), `api/constants.py` automatically switches `S3FileSystem` to Google Cloud Storage's S3-compatible endpoint (`https://storage.googleapis.com`, `s3v4`, `path` addressing, `when_required` checksums).
  - `firebase_admin.storage` (`upload_bytes`) also exists in `api/services/phase5/firebase_adapter.py` as an optional hybrid hook.

---

## 2. Exact Current Situation & Deployment Status

### State After Commit `57edb9f`
- **Legacy Vercel / Railway Setup:**
  - `.vercel/` and `.vercelignore` are still in the repo, and Sentry's `automaticVercelMonitors: true` remains in `ui/next.config.ts`. Railway currently hosts the legacy API + MinIO (referenced in `docs/firebase-cloudrun-deploy.md`).
- **Prepared GCP / Firebase Stack:**
  - **UI (`zcloud-voice-ui`):** Configured for Firebase App Hosting in `asia-southeast1` (Singapore) via `firebase.json` and `ui/apphosting.yaml`.
  - **API (`zcloud-voice-api`):** Configured for Cloud Run in `asia-south1` (Mumbai) via `scripts/deploy_firebase_stack.sh` and `api/Dockerfile` (single container running `ari_manager`, `campaign_orchestrator`, `uvicorn`, and `arq` via `scripts/start_services_docker.sh`).
  - **DB / Auth / Storage:** Supabase PostgreSQL, Firebase Auth + OSS JWT, External TLS Redis (e.g., Upstash), Firebase Storage (GCS S3-HMAC).

### Inspection of `scripts/deploy_firebase_stack.sh`, `ui/apphosting.yaml`, and `firebase.json`
Potential issues and edge cases when running `scripts/deploy_firebase_stack.sh` for real:
1. **Interactive Firebase CLI Prompts:**
   - `firebase apphosting:backends:create --backend "$BACKEND_ID" --primary-region "$APPHOSTING_REGION" --root-dir ui --project "$PROJECT"` can prompt interactively (for GitHub repo linking or confirmation) on first run if the backend doesn't exist yet.
   - `firebase apphosting:secrets:set "$1" --data-file "$TMP/value" --project "$PROJECT"` may prompt for confirmation or build/runtime grant depending on `firebase-tools` version unless `--force` is used.
2. **Hardcoded Values:**
   - `PROJECT="zcloud-voice-saas-bc93f"`, `REGION="asia-south1"`, `APPHOSTING_REGION="asia-southeast1"`, `SERVICE="zcloud-voice-api"`, `BACKEND_ID="zcloud-voice-ui"`, `MIN_INSTANCES=1`, `MAX_INSTANCES=1`.
   - Uses default Compute Engine SA (`${PROJECT_NUMBER}-compute@developer.gserviceaccount.com`) for Cloud Run runtime and Secret Manager access.
   - `ui/apphosting.yaml` hardcodes `NODE_OPTIONS=--max-old-space-size=6144` (6 GB heap) during `BUILD`, `PROXY_CLIENT_IP_HOPS="2"`, `NEXT_PUBLIC_APP_NAME="Z Cloud Voice"`, and `NEXT_PUBLIC_NODE_ENV=production`.
3. **Missing VPC Egress Flags (if using Memorystore):**
   - Neither `gcloud run jobs deploy "${SERVICE}-migrate"` nor `gcloud run deploy "$SERVICE"` includes `--vpc-egress` / `--network` flags. Fine for public Upstash Redis (`rediss://`), but **will fail** if you use GCP Memorystore.
4. **Cloud Run Migration Job Defaults:**
   - `gcloud run jobs deploy "${SERVICE}-migrate"` uses default CPU/memory (512Mi) and has no `--max-retries` / `--task-timeout` override.
5. **Firebase `ignore` vs App Hosting `rootDir`:**
   - `firebase.json` sets `"rootDir": "ui"`, while `"ignore"` lists root-level folders (`"api"`, `"pipecat"`, `"venv"`, etc.) alongside `"**/node_modules"`. This is harmless, though `.gcloudignore` governs Cloud Build.

### Environment Variables Matrix (`docs/firebase-cloudrun-deploy.md`)

#### `api/.env.cloudrun`
- **Required by `deploy_firebase_stack.sh` preflight (must be set):**
  - `ENVIRONMENT` (`production`), `DATABASE_URL` (`postgresql+asyncpg://...`), `REDIS_URL` (`rediss://...`), `UI_APP_URL` (`https://zcloud-voice-ui--zcloud-voice-saas-bc93f.asia-southeast1.hosted.app`), `FIREBASE_STORAGE_BUCKET` (`zcloud-voice-saas-bc93f.firebasestorage.app`), `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`
- **Forbidden in `api/.env.cloudrun` (managed by script / auto-detection):**
  - `MINIO_ENDPOINT`, `ENABLE_AWS_S3`, `BACKEND_API_ENDPOINT`, `RUN_MIGRATIONS`, `PROXY_SHARED_SECRET`
- **Required for production features / security (have unsafe defaults or empty if omitted):**
  - `OSS_JWT_SECRET` (defaults to `"change-me-in-production"` in `api/constants.py` — **critical to set**)
  - `DOGRAH_DEVOPS_SECRET` (unset by default)
  - `VAULT_ENCRYPTION_KEY` (empty by default; required for CRM vault)
  - `TURN_HOST`, `TURN_SECRET`, `ENABLE_COTURN` (TURN disabled unless `ENABLE_COTURN=true` and `TURN_SECRET` set)
  - `DEPLOYMENT_MODE` (defaults to `"oss"`; if set to `"saas"`, `CORS_ALLOWED_ORIGINS` **must** also be set or `api/app.py` raises `RuntimeError` at boot)
  - `FIREBASE_SERVICE_ACCOUNT_JSON`, `FIREBASE_PROJECT_ID` (required for Firebase Auth verification / FCM)
  - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (for HQ Google OAuth)
  - `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` (for Razorpay billing)
  - `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` (for welcome/invite emails)
  - `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_OTP_TEMPLATE_NAME` (for WhatsApp OTP)
  - `FALLBACK_GEMINI_API_KEY`, `FALLBACK_OPENAI_API_KEY`, `FALLBACK_DEEPGRAM_API_KEY`, `FALLBACK_CARTESIA_API_KEY`, `DEMO_SARVAM_API_KEY` (optional failover & Demo Studio)

#### `ui/.env.apphosting`
- **Required by `deploy_firebase_stack.sh` preflight (all 8 missing from repo by design, must be provided):**
  - `NEXT_PUBLIC_FIREBASE_API_KEY`, `NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN`, `NEXT_PUBLIC_FIREBASE_PROJECT_ID`, `NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET`, `NEXT_PUBLIC_FIREBASE_MESSAGING_SENDER_ID`, `NEXT_PUBLIC_FIREBASE_APP_ID`, `NEXT_PUBLIC_FIREBASE_MEASUREMENT_ID`, `NEXT_PUBLIC_RAZORPAY_KEY_ID`
- **Auto-managed by `deploy_firebase_stack.sh` / `ui/apphosting.yaml`:**
  - `BACKEND_URL`, `NEXT_PUBLIC_BACKEND_URL` (alias of `BACKEND_URL`), `NEXT_PUBLIC_WS_BACKEND_URL`, `PROXY_SHARED_SECRET`, `PROXY_CLIENT_IP_HOPS` (`"2"`), `NEXT_PUBLIC_APP_NAME` (`"Z Cloud Voice"`), `NEXT_PUBLIC_NODE_ENV` (`production`), `NODE_OPTIONS` (`--max-old-space-size=6144`)

---

## 3. Known Problems, Bugs & Risks

### Test Suite Failures (Verified Live)
- **UI (`vitest run` — 12 failed / 610 passed across 99 files):**
  1. **11 failures in `ui/src/lib/publicEmbedWidget.test.ts`:** Incomplete rebrand. `ui/public/embed/zcloud-widget.js` uses `.zcloud-chat-panel--inline` (and `Z Cloud Widget` strings), while the test still queries `.dograh-chat-panel--inline` and `.dograh-chat-bubble--assistant`. **Not a production blocker** — widget code was updated, test selectors were not.
  2. **1 failure in `ui/src/app/tools/config.test.ts`:** `ENOENT` opening `docs/api-reference/openapi.json`, which is not generated/committed in `docs/`. **Not a production blocker.**
- **Backend (`pytest` — 7,186 collected; `test_cloudrun_boot.py` 3/3 passed):**
  - The ~438 errors / ~80 failures occur when running `api/tests` without live PostgreSQL (`test_db` on `localhost:5432`) and Redis (`localhost:6379`) running, as required by `api/conftest.py` and `api/.env.test.example`. Unit tests without DB/Redis dependencies (like `api/tests/test_cloudrun_boot.py`) pass.

### Cross-Region (`asia-southeast1` ↔ `asia-south1`), Proxy & WebRTC/WS Risks
1. **HTTP Proxy Latency:** Browser HTTP calls go Browser → App Hosting (`asia-southeast1`) → Cloud Run (`asia-south1`) via `ui/src/app/api/v1/[...path]/route.ts`. Expect ~60–100 ms extra RTT per REST call, though live audio WebSockets connect directly to Cloud Run via `resolveBrowserWebSocketUrl()` in `ui/src/lib/apiClient.ts`.
2. **`PROXY_SHARED_SECRET` & Rate Limiting:**
   - `ui/src/app/api/v1/[...path]/route.ts` extracts the client IP from `X-Forwarded-For` using `PROXY_CLIENT_IP_HOPS=2` and forwards `x-zcv-client-ip` + `x-zcv-proxy-secret`.
   - If `PROXY_SHARED_SECRET` differs between Cloud Run and App Hosting, or if App Hosting's load balancer appends a different number of `X-Forwarded-For` hops than `2`, `api/services/security/rate_limit.py` falls back to the App Hosting server IP, causing **shared rate-limit lockouts across all users**.
3. **WebSocket Signaling (`resolveBrowserWebSocketUrl`) & Cloud Run Limits:**
   - `resolveBrowserWebSocketUrl()` uses `NEXT_PUBLIC_WS_BACKEND_URL` (baked at build time in `ui/apphosting.yaml`).
   - Cloud Run's `--timeout 3600` caps any single WebSocket/WebRTC signaling session at **60 minutes**.
   - `MIN_INSTANCES=0` would stall ARQ & campaigns; keeping `MIN_INSTANCES=1` and `MAX_INSTANCES=1` avoids duplicate `ari_manager` / `campaign_orchestrator` loops, but creates a single-instance bottleneck for concurrent calls.
4. **CORS (`api/app.py`):**
   - `DEPLOYMENT_MODE=oss` sets `allow_origins=["*"]`, `allow_credentials=False` (safe for same-origin `/api/v1` proxy and direct non-credentialed WebSockets). If you switch to `DEPLOYMENT_MODE=saas`, you **must** set `CORS_ALLOWED_ORIGINS` to the App Hosting URL or the API will crash on startup.

### Integration & Migration Risks
- **TURN Server (Critical for Browser WebRTC):** Cloud Run accepts **no inbound UDP**. Without an external `coturn` server (`ENABLE_COTURN=true`, `TURN_HOST`, `TURN_SECRET`), browser WebRTC calls behind symmetric NAT/corporate firewalls will fail ICE negotiation.
- **MinIO → GCS Migration:** `api/services/workflow_run_artifacts.py` stores `storage_backend` (`"minio"` vs `"s3"`) per recording row. Old recordings in Railway MinIO will 404/fail until objects are copied to `FIREBASE_STORAGE_BUCKET` and their DB `storage_backend` column is updated from `minio` to `s3`.
- **Google OAuth Redirects:** `api/hq/google.py` uses `<BACKEND_API_ENDPOINT>/api/v1/hq/auth/google/callback` (unless `GOOGLE_REDIRECT_URI` is set). You must register the new Cloud Run URL in Google Cloud Console.
- **n8n Webhooks & CRM Sync:** Both `api/hq/events.py` and `api/services/phase5/crm_sync.py` enforce SSRF protection (`assert_public_destination`). Self-hosted n8n on a private network requires `HQ_WEBHOOK_ALLOW_PRIVATE=true` (and public reachability from Cloud Run if n8n is not in the same VPC).

---

## 4. Remaining Development Roadmap

### Unfinished Core Features Before Client Onboarding
1. **Self-Serve Credit Top-Up UI (`ui/src/lib/billing/topup.ts`):** Currently stubbed (`throw new Error("Top-up not wired yet")` with `// TODO(razorpay)`). Plan checkout exists (`/api/v1/billing/razorpay/create-order`), but ad-hoc credit top-ups are not wired.
2. **Call Transfer Parity:** `exotel`, `vobiz`, and `vonage` throw `NotImplementedError` on `transfer_call` — Indian carrier (Exotel/Vobiz) live human escalation will fail if triggered on those providers.
3. **External TURN Infrastructure:** No `coturn` Terraform/VM setup is provisioned for Cloud Run WebRTC calls.
4. **Horizontal Scaling Separation:** Running `ari_manager`, `campaign_orchestrator`, `arq`, and `uvicorn` in one container forces `MAX_INSTANCES=1`. Splitting them (e.g., separate Cloud Run worker/job or GCE/GKE) is needed before scaling past 1 instance.
5. **Security Token Hardening:** Telephony media WS tokens are stateless/replayable (`TODO(security)` in `api/routes/telephony.py`).

---

### Step-by-Step Execution Checklist

#### (A) Immediate Fixes Before Running `scripts/deploy_firebase_stack.sh`
- [ ] Run `git submodule update --init pipecat`.
- [ ] Provision external TLS Redis (Upstash `rediss://...`) and external `coturn` server (`TURN_HOST`, `TURN_SECRET`, `ENABLE_COTURN=true`).
- [ ] Generate GCS HMAC keys (`gcloud storage hmac create ...`) and populate `api/.env.cloudrun` (including strong `OSS_JWT_SECRET`, `VAULT_ENCRYPTION_KEY`, `DOGRAH_DEVOPS_SECRET`, and all Railway secrets).
- [ ] Populate `ui/.env.apphosting` with all 8 `NEXT_PUBLIC_*` keys.
- [ ] Ensure `firebase apphosting:backends:create` is run/linked once if the backend doesn't exist yet (to avoid interactive CLI hang inside the script).
- [ ] Fix `ui/src/lib/publicEmbedWidget.test.ts` (`.dograh-chat-*` → `.zcloud-chat-*`) and generate `docs/api-reference/openapi.json` if you want CI green before deploy.

#### (B) Post-Deploy Verification Steps
- [ ] Add `https://zcloud-voice-ui--zcloud-voice-saas-bc93f.asia-southeast1.hosted.app` to Firebase Auth Authorized Domains.
- [ ] Update Google OAuth redirect URI (`<CLOUD_RUN_URL>/api/v1/hq/auth/google/callback`), Razorpay webhook (`<CLOUD_RUN_URL>/api/v1/billing/razorpay/webhook`), and telephony carrier webhooks.
- [ ] Verify `/api/config/version` on the UI returns `backend.status: "reachable"` and `turnEnabled: true`.
- [ ] Verify `PROXY_SHARED_SECRET` / `PROXY_CLIENT_IP_HOPS=2` by checking rate-limit keys in Redis show real caller IPs, not the App Hosting IP.
- [ ] Migrate Railway MinIO objects to `FIREBASE_STORAGE_BUCKET` and update `storage_backend` from `'minio'` to `'s3'` in Supabase PostgreSQL.
- [ ] Run one end-to-end browser WebRTC test call and one inbound/outbound phone call.

#### (C) Next Feature Development Sprints
- **Sprint 1 (Billing & Onboarding):** Wire Razorpay Checkout in `ui/src/lib/billing/topup.ts` and verify `PENDING` → `ACTIVE` webhook settlement + welcome email.
- **Sprint 2 (Telephony & Escalation):** Implement `transfer_call` for `exotel` and `vobiz` (or gate human-transfer UI by provider capability), and add one-time/short-TTL enforcement for `TELEPHONY_WS_TOKEN_ENFORCE=true`.
- **Sprint 3 (Scale & Reliability):** Decouple `campaign_orchestrator`, `ari_manager`, and `arq` from the web container so `zcloud-voice-api` can scale beyond `MAX_INSTANCES=1`.
