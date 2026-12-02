/**
 * Platform default AI/voice stack (2026). No model id is hard-coded anywhere else:
 * import from here. The voice worker applies the same defaults/overrides via its
 * own env (LLM_MODEL_PRIMARY / LLM_MODEL_COMPLEX), so these only describe the
 * values a tenant agent starts with.
 */
export const PRIMARY_LLM_MODEL = 'gemini-3.5-flash-lite';
export const COMPLEX_LLM_MODEL = 'gemini-3.8-flash';

export const DEFAULT_VOICE_PROVIDER = 'sarvam';
export const DEFAULT_VOICE_ID = 'shreya'; // Bulbul v3 speaker
export const DEFAULT_VOICE_LANGUAGE = 'en-IN';
export const DEFAULT_STT_PROVIDER = 'sarvam';
export const SARVAM_STT_MODEL = 'saaras:v3-realtime';
export const SARVAM_TTS_MODEL = 'bulbul:v3';

/** Retired Gemini text models that old agent versions may still carry. */
const LEGACY_LLM_MODELS = new Set([
  'gemini-2.5-flash',
  'gemini-2.5-flash-lite',
  'gemini-2.5-pro',
  'gemini-2.0-flash',
  'gemini-1.5-flash',
  'gemini-1.5-pro',
]);

export function normalizeAiModel(model?: string | null): string {
  const clean = (model || '').trim();
  return !clean || LEGACY_LLM_MODELS.has(clean) ? PRIMARY_LLM_MODEL : clean;
}
