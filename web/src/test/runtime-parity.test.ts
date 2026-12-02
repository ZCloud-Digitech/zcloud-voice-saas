import './helpers/system-context';
import fs from 'fs';
import path from 'path';
import { NextRequest } from 'next/server';
import { db } from '../lib/db';
import { GET as getRuntime } from '../app/api/internal/agent-runtime/route';
import { resolveInboundSipRoute } from '../services/sip.service';
import { createLiveKitSessionToken } from '../services/livekit.service';

if (!process.env.WORKER_API_SECRET) {
  const envPath = path.resolve(__dirname, '../../.env');
  if (fs.existsSync(envPath)) {
    fs.readFileSync(envPath, 'utf8').split(/\r?\n/).forEach((line) => {
      const m = line.match(/^\s*([\w.-]+)\s*=\s*(.*)?\s*$/);
      if (m && !process.env[m[1]]) process.env[m[1]] = (m[2] || '').trim().replace(/^["']|["']$/g, '');
    });
  }
}
const SECRET = process.env.WORKER_API_SECRET as string;

function assert(cond: unknown, msg: string) {
  if (!cond) {
    console.error(`❌ TEST FAILED: ${msg}`);
    throw new Error(`Assertion failed: ${msg}`);
  }
  console.log(`✅ TEST PASSED: ${msg}`);
}

async function runtimeFor(tenantId: string, agentId: string) {
  const url = `http://localhost/api/internal/agent-runtime?tenantId=${tenantId}&agentId=${agentId}`;
  const res = await getRuntime(new NextRequest(url, { headers: { authorization: `Bearer ${SECRET}` } }));
  return { status: res.status, body: await res.json() };
}

async function main() {
  console.log('🔎 Running runtime parity, locale and suspended/quota tests...\n');

  const tenantA = await db.tenant.findFirstOrThrow({ where: { name: 'Apex Dental Care' } });
  const tenantB = await db.tenant.findFirstOrThrow({ where: { name: 'Metro Health Clinic' } });
  const agentA = await db.agent.findFirstOrThrow({ where: { tenantId: tenantA.id, status: 'ACTIVE' } });
  const agentB = await db.agent.findFirstOrThrow({ where: { tenantId: tenantB.id, status: 'ACTIVE' } });

  // Distinct, recognisable data per tenant
  await db.knowledgeDocument.deleteMany({ where: { title: { startsWith: 'PARITY_' } } });
  await db.knowledgeDocument.create({
    data: { tenantId: tenantA.id, title: 'PARITY_A_POLICY', type: 'FAQ', status: 'READY', content: 'Tenant A only secret policy.' },
  });
  await db.knowledgeDocument.create({
    data: { tenantId: tenantB.id, title: 'PARITY_B_POLICY', type: 'FAQ', status: 'READY', content: 'Tenant B only secret policy.' },
  });
  // Seeded demo tenants are US clinics; switch tenant A to the schema defaults (India) for this run and
  // drop its stored profile so it is regenerated from the tenant locale.
  const originalTenant = { country: tenantA.country, timezone: tenantA.timezone };
  const originalProfile = await db.clinicProfile.findUnique({ where: { tenantId: tenantA.id } });
  await db.tenant.update({ where: { id: tenantA.id }, data: { country: 'IN', timezone: 'Asia/Kolkata' } });
  await db.clinicProfile.deleteMany({ where: { tenantId: tenantA.id } });
  const numberA = `+9144${Date.now().toString().slice(-8)}`;
  const phone = await db.phoneNumber.create({
    data: { tenantId: tenantA.id, number: numberA, formatted: numberA, status: 'ACTIVE', assignedAgentId: agentA.id, provider: 'Plivo' },
  });

  try {
    // 1. SIP and WebRTC receive the identical, tenant-scoped config
    const web = await runtimeFor(tenantA.id, agentA.id);
    assert(web.status === 200 && web.body.success, 'WebRTC runtime config resolves for tenant A');
    const sip = await resolveInboundSipRoute({ calledNumber: numberA, callerNumber: '+919876500000', callId: `parity-${Date.now()}` });
    assert(
      JSON.stringify(web.body.data) === JSON.stringify(sip.runtimeConfig),
      'SIP inbound and WebRTC use the exact same runtime config'
    );

    // 2. Tenant A never sees tenant B's knowledge
    const kbTitles = (web.body.data.knowledgeBase as any[]).map((k) => k.title);
    assert(kbTitles.includes('PARITY_A_POLICY') && !kbTitles.includes('PARITY_B_POLICY'), "Tenant A config contains only tenant A's knowledge");
    assert(web.body.data.tenantId === tenantA.id, 'Config is stamped with the calling tenant id');

    // 3. A foreign agent id cannot be used with another tenant's id
    const cross = await runtimeFor(tenantA.id, agentB.id);
    assert(cross.status === 404, "Tenant B's agent cannot be loaded under tenant A");

    // 4. India defaults, nothing invented
    const profile = web.body.data.clinicProfile;
    assert(profile.country === 'IN' && profile.dialCode === '+91', 'Locale defaults to India (+91)');
    assert(profile.timezone === 'Asia/Kolkata', 'Timezone defaults to Asia/Kolkata');
    assert(/112/.test(profile.emergencyInstruction) && !/911/.test(profile.emergencyInstruction), 'Emergency instruction uses 112/108, not 911');
    const serialized = JSON.stringify(web.body.data);
    const invented = ['info@clinic.com', 'reception@clinic.example.com', 'https://clinic.example.com', '100 Medical Center Blvd', 'Main Clinic Location', '234-5678 FALLBACK'];
    assert(!invented.some((x) => serialized.includes(x)) && !serialized.includes('America/New_York'), 'No invented placeholder phone, e-mail, address or US timezone in config');
    assert(profile.phone === tenantA.phone && profile.email === tenantA.email, "Phone and e-mail come from the tenant's own record");

    // 5. Suspended tenant: 403 on WebRTC, rejected on SIP, no token
    await db.tenant.update({ where: { id: tenantA.id }, data: { status: 'SUSPENDED' } });
    const suspendedWeb = await runtimeFor(tenantA.id, agentA.id);
    assert(suspendedWeb.status === 403 && suspendedWeb.body.error.code === 'TENANT_INACTIVE', 'Suspended tenant is rejected with 403 on the WebRTC path');
    let sipErr = '';
    try {
      await resolveInboundSipRoute({ calledNumber: numberA, callerNumber: '+919876500000', callId: `parity-s-${Date.now()}` });
    } catch (e: any) {
      sipErr = e.message;
    }
    assert(sipErr.includes('TENANT_INACTIVE'), 'Suspended tenant is rejected on the SIP path');
    let tokenErr: any = null;
    try {
      await createLiveKitSessionToken({ tenantId: tenantA.id, agentId: agentA.id, environment: 'development' });
    } catch (e: any) {
      tokenErr = e;
    }
    assert(tokenErr?.statusCode === 403, 'Suspended tenant gets no browser LiveKit token (403)');
    await db.tenant.update({ where: { id: tenantA.id }, data: { status: 'ACTIVE' } });

    // 6. Over quota: 402 on WebRTC and SIP
    await db.usageRecord.create({ data: { tenantId: tenantA.id, metricType: 'VOICE_MINUTES', quantity: 10_000_000 } });
    const overWeb = await runtimeFor(tenantA.id, agentA.id);
    assert(overWeb.status === 402 && overWeb.body.error.code === 'QUOTA_EXCEEDED', 'Over-quota tenant is rejected with 402 on the WebRTC path');
    let quotaErr = '';
    try {
      await resolveInboundSipRoute({ calledNumber: numberA, callerNumber: '+919876500000', callId: `parity-q-${Date.now()}` });
    } catch (e: any) {
      quotaErr = e.message;
    }
    assert(quotaErr.includes('QUOTA_EXCEEDED'), 'Over-quota tenant is rejected on the SIP path');
    let quotaTokenErr: any = null;
    try {
      await createLiveKitSessionToken({ tenantId: tenantA.id, agentId: agentA.id, environment: 'development' });
    } catch (e: any) {
      quotaTokenErr = e;
    }
    assert(quotaTokenErr?.statusCode === 402, 'Over-quota tenant gets no browser LiveKit token (402)');

    // 7. SIP number matching is exact, never substring
    let partialErr = '';
    try {
      await resolveInboundSipRoute({ calledNumber: numberA.slice(0, -3), callerNumber: '+919876500000' });
    } catch (e: any) {
      partialErr = e.message;
    }
    assert(partialErr.includes('PHONE_NUMBER_NOT_FOUND'), 'A partial number does not route to another tenant');
  } finally {
    await db.tenant.update({ where: { id: tenantA.id }, data: { status: 'ACTIVE', ...originalTenant } });
    await db.clinicProfile.deleteMany({ where: { tenantId: tenantA.id } });
    if (originalProfile) await db.clinicProfile.create({ data: originalProfile });
    await db.usageRecord.deleteMany({ where: { tenantId: tenantA.id, quantity: 10_000_000 } });
    await db.call.deleteMany({ where: { recipientNumber: numberA } });
    await db.phoneNumber.delete({ where: { id: phone.id } }).catch(() => undefined);
    await db.knowledgeDocument.deleteMany({ where: { title: { startsWith: 'PARITY_' } } });
  }
  console.log('\n🎉 All runtime parity, locale and suspended/quota tests PASSED!');
}

main()
  .catch((e) => {
    console.error('Fatal test error:', e);
    process.exit(1);
  })
  .finally(() => db.$disconnect());
