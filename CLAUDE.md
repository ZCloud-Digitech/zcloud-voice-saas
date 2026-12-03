@AGENTS.md

# Z Cloud Voice (ZCloud Digitech)

White-label of the open-source Dograh platform (BSD-2-Clause: keep `LICENSE` and its copyright notice intact).

## Layout
- `api/`: FastAPI backend, SQLAlchemy async + Alembic, ARQ workers; Pipecat pipelines in `api/services/pipecat/`, model/voice catalog in `api/services/configuration/` (`registry.py`, `options/`).
- `ui/`: Next.js 15 + React 19 dashboard. Branding lives in `ui/src/components/BrandLogo.tsx`, `ui/public/zcloud-*.svg`, `ui/src/app/layout.tsx` metadata, `Footer.tsx`.
- `pipecat/`: Pipecat fork (git submodule). Change provider behaviour in `api/` adapters; touch the submodule only when unavoidable.

## Rules
1. Strict multi-tenant isolation: every DB query, knowledge lookup, tool call and webhook is scoped to the calling organization; agents only speak that organization's knowledge base, hours and configuration. Never leak global or other-tenant data.
2. Stack defaults: Sarvam STT `saaras:v3-realtime` (realtime websocket) or `saaras:v3` / `saarika:v2.5`; Sarvam TTS `bulbul:v3`; Gemini `gemini-3.5-flash-lite` (AI Studio default), `gemini-3.5-flash` for harder tool turns. Do not add retired models (`gemini-2.x`, `bulbul:v2`): the providers reject them.
3. Languages first: Tamil, Thanglish, English (en-IN / ta-IN, `unknown` = auto-detect). India defaults: +91, Asia/Kolkata, emergency 112 / 108.
4. Branding: user-visible text says "Z Cloud Voice" by "ZCloud Digitech". Keep "Dograh" only where it names the external Dograh cloud (Dograh account, hosted models / Model Proxy, service keys, billing), internal identifiers, env vars, package names and the submodule.
5. Secrets: `.env`, `api/.env`, `ui/.env` stay git-ignored; never print or commit key values. Provider keys are entered per organization in the UI (Settings -> Models).

## Workflow
- Before editing files, show a brief 4-bullet plan (goal, files, approach, verification).
- Setup and run: `uv run scripts/dev.py setup` then `uv run scripts/dev.py up -d` (see `AGENTS.md`).
- Verify before committing: `venv/bin/python -m pytest api/tests/<relevant tests>` and in `ui/`: `npm test` and `npm run build`.
- After each verified task, commit and push to `origin main`. Never push with failing tests; say plainly what was and wasn't verified.
