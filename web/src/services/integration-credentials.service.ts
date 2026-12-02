import { db } from '@/lib/db';
import { decryptSecret } from '@/lib/encryption';

/**
 * Tenant-scoped provider credentials for outbound integrations.
 *
 * Contract (stored on the tenant's Integration row):
 * - `credentialsEncrypted`: encrypted JSON with the secrets
 * - `configJson`: plain JSON with non-secret settings (ids, sheet name ...)
 *
 * WHATSAPP         secrets: accessToken            config: phoneNumberId, templateName?, templateLanguage?
 * GOOGLE_CALENDAR  secrets: accessToken | (refreshToken, clientId, clientSecret)   config: calendarId?
 * GOOGLE_SHEETS    secrets: accessToken | (refreshToken, clientId, clientSecret)   config: spreadsheetId, sheetName?
 *
 * Returns null when the tenant has no CONNECTED integration with usable credentials,
 * in which case callers must report SKIPPED, never a fabricated success.
 */
export type IntegrationProvider = 'WHATSAPP' | 'GOOGLE_CALENDAR' | 'GOOGLE_SHEETS';

export interface ResolvedIntegration {
  integrationId: string;
  settings: Record<string, any>;
}

function parseJson(raw: string | null | undefined): Record<string, any> {
  if (!raw) return {};
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}

export async function getIntegration(
  tenantId: string,
  provider: IntegrationProvider
): Promise<ResolvedIntegration | null> {
  const integration = await db.integration.findFirst({
    where: { tenantId, provider, status: 'CONNECTED' },
  });
  if (!integration || !integration.credentialsEncrypted) return null;

  const decrypted = decryptSecret(integration.credentialsEncrypted);
  if (!decrypted) return null;
  const secrets = parseJson(decrypted);
  if (Object.keys(secrets).length === 0) return null;

  return {
    integrationId: integration.id,
    settings: { ...parseJson(integration.configJson), ...secrets },
  };
}

/** Exchanges a refresh token for an access token, or returns the stored access token. */
export async function getGoogleAccessToken(settings: Record<string, any>): Promise<string> {
  if (settings.accessToken && typeof settings.accessToken === 'string') return settings.accessToken;
  const { refreshToken, clientId, clientSecret } = settings;
  if (!refreshToken || !clientId || !clientSecret) {
    throw new Error('Google credentials need an accessToken or refreshToken + clientId + clientSecret.');
  }
  const res = await fetch('https://oauth2.googleapis.com/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      grant_type: 'refresh_token',
      refresh_token: refreshToken,
      client_id: clientId,
      client_secret: clientSecret,
    }),
    signal: AbortSignal.timeout(8000),
  });
  const body: any = await res.json().catch(() => ({}));
  if (!res.ok || !body.access_token) {
    throw new Error(`Google token refresh failed (${res.status}): ${body.error_description || body.error || 'no access_token'}`);
  }
  return body.access_token as string;
}

export async function describeHttpError(res: Response): Promise<string> {
  const text = await res.text().catch(() => '');
  return `HTTP ${res.status}${text ? `: ${text.slice(0, 300)}` : ''}`;
}
