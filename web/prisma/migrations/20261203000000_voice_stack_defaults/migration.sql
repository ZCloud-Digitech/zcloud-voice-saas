-- AlterTable: new agent versions start on the Sarvam + Gemini 3.5 Flash-Lite stack
ALTER TABLE "agent_versions" ALTER COLUMN "voiceProvider" SET DEFAULT 'sarvam',
ALTER COLUMN "voiceId" SET DEFAULT 'shreya',
ALTER COLUMN "voiceLanguage" SET DEFAULT 'en-IN',
ALTER COLUMN "aiModel" SET DEFAULT 'gemini-3.5-flash-lite',
ALTER COLUMN "sttProvider" SET DEFAULT 'sarvam';

-- Data: retired Gemini text models are no longer served; move existing rows to the primary model.
UPDATE "agent_versions"
SET "aiModel" = 'gemini-3.5-flash-lite'
WHERE "aiModel" IN (
  'gemini-2.5-flash', 'gemini-2.5-flash-lite', 'gemini-2.5-pro',
  'gemini-2.0-flash', 'gemini-1.5-flash', 'gemini-1.5-pro'
);
