import './helpers/system-context';
import fs from 'fs';
import path from 'path';
import { db } from '../lib/db';
import { encryptSecret } from '../lib/encryption';
import { whatsappService } from '../services/whatsapp.service';
import { googleSheetsService } from '../services/google-sheets.service';
import { googleCalendar } from '../services/calendar.service';
import { executeSipTransfer, sipTransferDeps } from '../services/sip.service';

if (!process.env.ENCRYPTION_KEY) {
  const envPath = path.resolve(__dirname, '../../.env');
  if (fs.existsSync(envPath)) {
    fs.readFileSync(envPath, 'utf8').split(/\r?\n/).forEach((line) => {
      const m = line.match(/^\s*([\w.-]+)\s*=\s*(.*)?\s*$/);
      if (m && !process.env[m[1]]) process.env[m[1]] = (m[2] || '').trim().replace(/^["']|["']$/g, '');
    });
  }
}

function assert(cond: unknown, msg: string) {
  if (!cond) {
    console.error(`❌ TEST FAILED: ${msg}`);
    throw new Error(`Assertion failed: ${msg}`);
  }
  console.log(`✅ TEST PASSED: ${msg}`);
}

type Call = { url: string; init: any };
const realFetch = globalThis.fetch;
let calls: Call[] = [];
let responder: (url: string, init: any) => { status: number; body: any } = () => ({ status: 200, body: {} });

function installFetch() {
  calls = [];
  globalThis.fetch = (async (url: any, init: any) => {
    calls.push({ url: String(url), init });
    const { status, body } = responder(String(url), init);
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }) as any;
}

async function connect(tenantId: string, provider: string, secrets: object, config: object = {}) {
  await db.integration.deleteMany({ where: { tenantId, provider } });
  return db.integration.create({
    data: {
      tenantId,
      provider,
      name: provider,
      status: 'CONNECTED',
      credentialsEncrypted: encryptSecret(JSON.stringify(secrets)),
      configJson: JSON.stringify(config),
    } as any,
  });
}

async function main() {
  console.log('🔎 Truthful integration status tests...\n');
  const tenant = await db.tenant.findFirstOrThrow({ where: { name: 'Apex Dental Care' } });
  const other = await db.tenant.findFirstOrThrow({ where: { name: 'Metro Health Clinic' } });
  const tenantId = tenant.id;
  await db.integration.deleteMany({ where: { tenantId, provider: { in: ['WHATSAPP', 'GOOGLE_CALENDAR', 'GOOGLE_SHEETS'] } } });
  installFetch();

  const wa = {
    bookingId: 'booking-truth-1', customerName: 'Asha', phone: '+91 98765 43210', serviceName: 'Cleaning',
    date: '2030-01-15', time: '10:00', clinicName: 'Apex Dental Care', tenantId,
  };
  const sheet = {
    bookingId: 'booking-truth-1', customerName: 'Asha', phone: '+919876543210', serviceName: 'Cleaning',
    date: '2030-01-15', time: '10:00', timezone: 'Asia/Kolkata', tenantId, status: 'UPCOMING', createdAt: new Date().toISOString(),
  };
  const cal = {
    id: 'booking-truth-1', tenantId, title: 'Cleaning - Asha', serviceName: 'Cleaning', date: '2030-01-15',
    time: '10:00', durationMinutes: 30, patientName: 'Asha', phone: '+919876543210', timezone: 'Asia/Kolkata',
  };

  try {
    // ---------- 1. Not connected => SKIPPED, no id, no HTTP call
    const w0 = await whatsappService.sendAppointmentConfirmation(wa);
    const s0 = await googleSheetsService.syncAppointment(sheet);
    const c0 = await googleCalendar.syncEvent(cal);
    assert(w0.whatsappStatus === 'SKIPPED' && !w0.whatsappMessageId && !w0.success, 'WhatsApp without integration is SKIPPED with no message id');
    assert(s0.sheetSyncStatus === 'SKIPPED' && !s0.sheetRowId && !s0.success, 'Sheets without integration is SKIPPED with no row id');
    assert(c0.status === 'SKIPPED' && !c0.googleEventId && !c0.success, 'Calendar without integration is SKIPPED with no event id');
    assert(calls.length === 0, 'No provider call is made when nothing is connected');

    // ---------- 2. Connected + provider success => real ids from the provider response
    await connect(tenantId, 'WHATSAPP', { accessToken: 'wa-token' }, { phoneNumberId: '12345' });
    await connect(tenantId, 'GOOGLE_SHEETS', { accessToken: 'g-token' }, { spreadsheetId: 'sheet-abc', sheetName: 'Bookings' });
    await connect(tenantId, 'GOOGLE_CALENDAR', { accessToken: 'g-token' }, { calendarId: 'clinic@example.com' });
    responder = (url) => {
      if (url.includes('graph.facebook.com')) return { status: 200, body: { messages: [{ id: 'wamid.REAL123' }] } };
      if (url.includes('sheets.googleapis.com')) return { status: 200, body: { updates: { updatedRange: 'Bookings!A7:K7' } } };
      if (url.includes('googleapis.com/calendar')) return { status: 200, body: { id: 'gcal-real-evt-1' } };
      return { status: 500, body: {} };
    };
    const w1 = await whatsappService.sendAppointmentConfirmation(wa);
    const s1 = await googleSheetsService.syncAppointment(sheet);
    const c1 = await googleCalendar.syncEvent(cal);
    assert(w1.success && w1.whatsappStatus === 'SENT' && w1.whatsappMessageId === 'wamid.REAL123', 'WhatsApp SENT carries the real wamid from Meta');
    assert(s1.success && s1.sheetSyncStatus === 'SUCCESS' && s1.sheetRowId === 'Bookings!A7:K7', 'Sheets SUCCESS carries the real updated range');
    assert(c1.success && c1.status === 'SYNCED' && c1.googleEventId === 'gcal-real-evt-1', 'Calendar SYNCED carries the real Google event id');
    const waCall = calls.find((c) => c.url.includes('graph.facebook.com/v20.0/12345/messages'));
    assert(waCall && JSON.parse(waCall.init.body).to === '919876543210', 'WhatsApp request targets the tenant phoneNumberId and a digits-only recipient');
    assert(waCall!.init.headers.Authorization === 'Bearer wa-token', "WhatsApp uses this tenant's token");
    const calCall = calls.find((c) => c.url.includes('/calendars/clinic%40example.com/events'));
    const calBody = JSON.parse(calCall!.init.body);
    assert(calBody.start.timeZone === 'Asia/Kolkata' && calBody.end.dateTime === '2030-01-15T10:30:00', 'Calendar event uses tenant timezone and a 30 min end');

    // ---------- 3. Provider error => FAILED with the reason, no id
    responder = () => ({ status: 401, body: { error: { message: 'Invalid OAuth access token' } } });
    const w2 = await whatsappService.sendAppointmentConfirmation({ ...wa, bookingId: 'booking-truth-2' });
    const s2 = await googleSheetsService.syncAppointment({ ...sheet, bookingId: 'booking-truth-2' });
    const c2 = await googleCalendar.syncEvent({ ...cal, id: 'booking-truth-2' });
    assert(w2.whatsappStatus === 'FAILED' && !w2.whatsappMessageId && /401/.test(w2.error || ''), 'WhatsApp provider error is FAILED with the status and no id');
    assert(s2.sheetSyncStatus === 'FAILED' && !s2.sheetRowId, 'Sheets provider error is FAILED with no row id');
    assert(c2.status === 'FAILED' && !c2.googleEventId, 'Calendar provider error is FAILED with no event id');

    // ---------- 4. 200 without an id is not a success
    responder = () => ({ status: 200, body: {} });
    const w3 = await whatsappService.sendAppointmentConfirmation({ ...wa, bookingId: 'booking-truth-3' });
    const c3 = await googleCalendar.syncEvent({ ...cal, id: 'booking-truth-3' });
    assert(w3.whatsappStatus === 'FAILED' && c3.status === 'FAILED', 'A 2xx response without a message/event id is reported FAILED');

    // ---------- 5. Credentials are tenant-scoped
    await db.integration.deleteMany({ where: { tenantId: other.id, provider: 'WHATSAPP' } });
    calls = [];
    const wOther = await whatsappService.sendAppointmentConfirmation({ ...wa, tenantId: other.id, bookingId: 'booking-truth-4' });
    assert(wOther.whatsappStatus === 'SKIPPED' && calls.length === 0, "Another tenant cannot use this tenant's WhatsApp credentials");

    // ---------- 6. SIP transfer: SKIPPED / FAILED / TRANSFERRED are all truthful
    const callRow = await db.call.create({
      data: { tenantId, callerNumber: '+919876500000', direction: 'INBOUND', status: 'IN_PROGRESS', startedAt: new Date() } as any,
    });
    const savedEnv = { ...process.env };
    delete process.env.LIVEKIT_URL;
    delete process.env.LIVEKIT_API_KEY;
    delete process.env.LIVEKIT_API_SECRET;
    const t1 = await executeSipTransfer({ tenantId, callId: callRow.id, roomName: 'r', participantIdentity: 'p' });
    assert(t1.status === 'SKIPPED' && !t1.transferred && t1.error === 'LIVEKIT_NOT_CONFIGURED', 'Transfer without LiveKit credentials is SKIPPED, not "transferred"');
    assert(!/connecting you|transferring you/i.test(t1.fallbackMessage), 'SKIPPED transfer never tells the caller they are being connected');
    const afterSkip = await db.call.findUnique({ where: { id: callRow.id } });
    assert(afterSkip?.status === 'IN_PROGRESS', 'A skipped transfer does not mark the call TRANSFERRED');

    process.env.LIVEKIT_URL = 'wss://livekit.test.invalid';
    process.env.LIVEKIT_API_KEY = 'k';
    process.env.LIVEKIT_API_SECRET = 's';
    delete process.env.SIP_SIMULATION_MODE;
    sipTransferDeps.createSipClient = () => ({ transferSipParticipant: async () => { throw new Error('carrier rejected REFER (603)'); } }) as any;
    const t2 = await executeSipTransfer({ tenantId, callId: callRow.id, roomName: 'r', participantIdentity: 'p' });
    assert(t2.status === 'FAILED' && !t2.transferred && /603/.test(t2.error || ''), 'A rejected REFER is FAILED with the carrier error');
    const afterFail = await db.call.findUnique({ where: { id: callRow.id }, include: { events: true } });
    assert(afterFail?.status === 'IN_PROGRESS' && afterFail.events.some((e) => e.eventType === 'TRANSFER_FAILED'), 'Failed transfer leaves the call active and records TRANSFER_FAILED');

    let referTo = '';
    sipTransferDeps.createSipClient = () => ({ transferSipParticipant: async (_r: string, _p: string, uri: string) => { referTo = uri; return {}; } }) as any;
    const t3 = await executeSipTransfer({ tenantId, callId: callRow.id, roomName: 'r', participantIdentity: 'p' });
    assert(t3.status === 'TRANSFERRED' && t3.transferred && t3.mode === 'SIP_REFER' && referTo.startsWith('sip:+'), 'An accepted REFER is TRANSFERRED to the tenant-configured number');
    const afterOk = await db.call.findUnique({ where: { id: callRow.id } });
    assert(afterOk?.status === 'TRANSFERRED', 'Only an accepted REFER marks the call TRANSFERRED');

    // No destination configured => SKIPPED and never an invented number
    const noDest = await db.tenant.create({ data: { name: 'No Destination Clinic', status: 'ACTIVE' } as any });
    try {
      const t4 = await executeSipTransfer({ tenantId: noDest.id, roomName: 'r', participantIdentity: 'p' });
      assert(t4.status === 'SKIPPED' && t4.error === 'NO_TRANSFER_DESTINATION' && t4.targetNumber === '', 'No configured transfer number is SKIPPED with no invented fallback number');
    } finally {
      await db.clinicProfile.deleteMany({ where: { tenantId: noDest.id } });
      await db.tenant.delete({ where: { id: noDest.id } });
    }
    Object.assign(process.env, savedEnv);
    await db.callEvent.deleteMany({ where: { callId: callRow.id } });
    await db.call.delete({ where: { id: callRow.id } });
  } finally {
    globalThis.fetch = realFetch;
    await db.integration.deleteMany({ where: { tenantId, provider: { in: ['WHATSAPP', 'GOOGLE_CALENDAR', 'GOOGLE_SHEETS'] } } });
  }
  console.log('\n🎉 All truthful integration tests PASSED!');
}

main()
  .catch((e) => {
    console.error('Fatal test error:', e);
    process.exit(1);
  })
  .finally(() => db.$disconnect());
