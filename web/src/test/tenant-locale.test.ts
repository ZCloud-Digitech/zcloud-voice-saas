import './helpers/system-context';
import { resolveTenantLocale, normalizePhoneForTenant, emergencyInstructionFor } from '@/lib/tenant-locale';

function assert(cond: unknown, msg: string) {
  if (!cond) {
    console.error(`❌ FAILED: ${msg}`);
    process.exit(1);
  }
  console.log(`✅ PASSED: ${msg}`);
}

const india = resolveTenantLocale(null);
assert(india.country === 'IN' && india.timezone === 'Asia/Kolkata' && india.dialCode === '+91', 'defaults are India (+91, Asia/Kolkata)');
assert(india.emergencyNumbers.includes('112') && india.emergencyNumbers.includes('108'), 'default emergency numbers are 112 / 108');
assert(!india.emergencyInstruction.includes('911'), 'no US emergency number in the default instruction');

const us = resolveTenantLocale({ country: 'us', timezone: 'America/Chicago' });
assert(us.dialCode === '+1' && us.timezone === 'America/Chicago' && us.emergencyNumbers === '911', 'tenant country/timezone override the defaults');

const badTz = resolveTenantLocale({ country: 'IN', timezone: 'Mars/Olympus' });
assert(badTz.timezone === 'Asia/Kolkata', 'invalid timezone falls back to the country default');

assert(normalizePhoneForTenant('98765 43210', '+91') === '+919876543210', '10-digit national number gets the tenant dial code');
assert(normalizePhoneForTenant('+1 (415) 555-0123', '+91') === '+14155550123', 'explicit international numbers are kept');
assert(emergencyInstructionFor('112').includes('112'), 'instruction mentions the configured number');
console.log('🌏 All tenant locale tests PASSED!');
