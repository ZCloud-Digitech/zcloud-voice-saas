import { db } from '@/lib/db';
import { decryptSecret } from '@/lib/encryption';
import { resolveTenantBusinessRules } from '@/services/rules.service';
import { clinicService } from '@/services/clinic.service';
import { resolveTenantLocale } from '@/lib/tenant-locale';
import {
  COMPLEX_LLM_MODEL,
  DEFAULT_STT_PROVIDER,
  DEFAULT_VOICE_ID,
  DEFAULT_VOICE_LANGUAGE,
  DEFAULT_VOICE_PROVIDER,
  normalizeAiModel,
} from '@/lib/models';

function safeJsonParse(val: string | null | undefined, fallback: any = {}) {
  if (!val) return fallback;
  try {
    return JSON.parse(val);
  } catch {
    return fallback;
  }
}

export interface RuntimeConfigTenant {
  id: string;
  name: string;
  phone?: string | null;
  email?: string | null;
  country?: string | null;
  timezone?: string | null;
  address?: string | null;
  city?: string | null;
  state?: string | null;
  postalCode?: string | null;
}

/**
 * The single place that turns (tenant, agent, version) into the runtime config
 * the voice worker receives. Used by BOTH the WebRTC path (agent-runtime) and the
 * inbound SIP path, so the two can never drift apart.
 *
 * Isolation guarantees:
 * - Everything is looked up by `tenant.id` (never by a caller-supplied id).
 * - Nothing is invented: a missing service list, phone, e-mail, address or
 *   knowledge base stays empty so the worker can say "I don't have that" instead
 *   of reciting another business's defaults.
 */
export async function buildRuntimeConfig(params: {
  tenant: RuntimeConfigTenant;
  agent: { id: string; name: string };
  version: any;
}) {
  const { tenant, agent, version } = params;
  const tenantId = tenant.id;
  const locale = resolveTenantLocale(tenant);

  let profileData: any = null;
  let servicesList: string[] = [];
  let hoursSchedule: any = null;
  try {
    profileData = await clinicService.getClinicProfile(tenantId);
    const activeServices = await clinicService.listServices(tenantId, true);
    servicesList = activeServices.map((s) => s.name);
    hoursSchedule = await clinicService.getBusinessHours(tenantId);
  } catch (e) {
    console.warn('[runtime-config] clinic profile lookup failed; leaving fields unset:', e);
  }

  const [knowledgeDocs, integrations] = await Promise.all([
    db.knowledgeDocument.findMany({
      where: { tenantId, status: 'READY' },
      select: { title: true },
    }),
    db.integration.findMany({
      where: { tenantId, status: 'CONNECTED' },
      select: { provider: true, credentialsEncrypted: true },
    }),
  ]);

  const byokCredentials: Record<string, string> = {};
  for (const int of integrations) {
    if (!int.credentialsEncrypted) continue;
    const decrypted = decryptSecret(int.credentialsEncrypted);
    if (!decrypted) continue;
    if (int.provider === 'BYOK_SARVAM') byokCredentials.sarvamApiKey = decrypted;
    if (int.provider === 'BYOK_GEMINI') byokCredentials.geminiApiKey = decrypted;
    if (int.provider === 'BYOK_OPENAI') byokCredentials.openaiApiKey = decrypted;
  }

  const addressParts = [tenant.address, tenant.city, tenant.state, tenant.postalCode].filter(Boolean);
  const formattedAddress = addressParts.join(', ') || undefined;
  const emergencyInstruction = profileData?.emergencyInstruction || locale.emergencyInstruction;
  const voiceLanguage = version.voiceLanguage || DEFAULT_VOICE_LANGUAGE;
  const llmIsLocal = version.aiModel?.includes('qwen') || version.aiModel?.includes('ollama');

  return {
    tenantId,
    agentId: agent.id,
    agentVersionId: version.id,
    name: agent.name,
    prompt: version.prompt || version.systemInstructions || 'You are a professional clinic AI voice assistant.',
    greeting: version.greeting || 'Hello, how can I help you today?',
    closingMessage: version.closingMessage || 'Thank you for calling. Goodbye.',
    personality: version.personality || 'professional, empathetic, concise',
    tone: version.tone || 'warm',
    temperature: version.temperature ?? 0.7,
    maxTokens: version.maxTokens ?? 500,
    voiceProvider: version.voiceProvider || DEFAULT_VOICE_PROVIDER,
    voiceId: version.voiceId || DEFAULT_VOICE_ID,
    voiceLanguage,
    aiModel: normalizeAiModel(version.aiModel),
    aiModelComplex: COMPLEX_LLM_MODEL,
    llmProvider: version.llmProvider || (llmIsLocal ? 'ollama' : 'gemini'),
    llmBaseUrl: version.llmBaseUrl || (llmIsLocal ? 'http://127.0.0.1:11434' : undefined),
    sttProvider: version.sttProvider || DEFAULT_STT_PROVIDER,
    aiMode:
      version.llmProvider === 'ollama' || version.aiModel?.includes('qwen')
        ? 'LOCAL_AI'
        : version.llmProvider === 'hybrid'
          ? 'HYBRID'
          : 'CLOUD_AI',
    toolsConfig: safeJsonParse(version.toolsConfigJson, {}),
    businessRules: resolveTenantBusinessRules(tenantId, version.businessRulesJson, emergencyInstruction),
    businessHours: hoursSchedule ? { schedule: hoursSchedule } : safeJsonParse(version.businessHoursJson, {}),
    transferRules: safeJsonParse(version.transferRulesJson, {}),
    byokCredentials,
    languageSettings: {
      voiceLanguage,
      routeThanglishToSarvam: true,
      multilingualMode: true,
    },
    clinicProfile: {
      name: profileData?.clinicName || tenant.name,
      phone: profileData?.phone || tenant.phone || undefined,
      email: profileData?.email || tenant.email || undefined,
      country: locale.country,
      dialCode: locale.dialCode,
      timezone: profileData?.timezone || locale.timezone,
      address: profileData?.address || formattedAddress,
      website: profileData?.website || undefined,
      emergencyNumbers: locale.emergencyNumbers,
      emergencyInstruction,
      services: servicesList,
    },
    // Titles only: content is retrieved per question (top 4 chunks, tenant-scoped hybrid search),
    // so full documents are never shipped to the worker or stuffed into the prompt.
    knowledgeBase: knowledgeDocs.map((doc) => ({ title: doc.title })),
  };
}
