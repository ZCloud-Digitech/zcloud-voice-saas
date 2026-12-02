/**
 * Tenant locale defaults. Everything the voice agent says about country,
 * time zone, dial code or emergency numbers comes from here, never from
 * hard-coded US values. Default market is India.
 */

export const DEFAULT_COUNTRY = 'IN';
export const DEFAULT_TIMEZONE = 'Asia/Kolkata';

interface CountryProfile {
  dialCode: string;
  timezone: string;
  /** Spoken form, e.g. "112 (ambulance 108)". */
  emergency: string;
}

const COUNTRIES: Record<string, CountryProfile> = {
  IN: { dialCode: '+91', timezone: 'Asia/Kolkata', emergency: '112 (ambulance 108)' },
  US: { dialCode: '+1', timezone: 'America/New_York', emergency: '911' },
  CA: { dialCode: '+1', timezone: 'America/Toronto', emergency: '911' },
  GB: { dialCode: '+44', timezone: 'Europe/London', emergency: '999' },
  AE: { dialCode: '+971', timezone: 'Asia/Dubai', emergency: '998 (police 999)' },
  SG: { dialCode: '+65', timezone: 'Asia/Singapore', emergency: '995 (police 999)' },
  AU: { dialCode: '+61', timezone: 'Australia/Sydney', emergency: '000' },
};

export interface TenantLocale {
  country: string;
  timezone: string;
  dialCode: string;
  emergencyNumbers: string;
  emergencyInstruction: string;
}

export function emergencyInstructionFor(emergencyNumbers: string): string {
  return `If this is a life-threatening medical emergency, please hang up immediately and call ${emergencyNumbers} or go to the nearest emergency room.`;
}

export function isValidTimezone(tz: string | null | undefined): tz is string {
  if (!tz) return false;
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: tz });
    return true;
  } catch {
    return false;
  }
}

export function resolveTenantLocale(
  tenant?: { country?: string | null; timezone?: string | null } | null
): TenantLocale {
  const code = (tenant?.country || DEFAULT_COUNTRY).trim().toUpperCase();
  const profile = COUNTRIES[code] || COUNTRIES[DEFAULT_COUNTRY];
  const known = Boolean(COUNTRIES[code]);
  const timezone = isValidTimezone(tenant?.timezone)
    ? (tenant!.timezone as string)
    : known
      ? profile.timezone
      : DEFAULT_TIMEZONE;
  return {
    country: known ? code : DEFAULT_COUNTRY,
    timezone,
    dialCode: profile.dialCode,
    emergencyNumbers: profile.emergency,
    emergencyInstruction: emergencyInstructionFor(profile.emergency),
  };
}

/**
 * Normalises a spoken/typed phone number to E.164 using the tenant's dial code
 * for bare national numbers (10 digits, or 11 with a leading 0 trunk prefix).
 */
export function normalizePhoneForTenant(raw: string, dialCode: string = COUNTRIES[DEFAULT_COUNTRY].dialCode): string {
  const cleaned = (raw || '').replace(/[^\d+]/g, '').trim();
  if (!cleaned) return '';
  if (cleaned.startsWith('+')) return cleaned;
  const dialDigits = dialCode.replace(/\D/g, '');
  if (cleaned.length === 10) return `${dialCode}${cleaned}`;
  if (cleaned.length === 11 && cleaned.startsWith('0')) return `${dialCode}${cleaned.slice(1)}`;
  if (cleaned.startsWith(dialDigits) && cleaned.length >= dialDigits.length + 8) return `+${cleaned}`;
  return cleaned;
}
