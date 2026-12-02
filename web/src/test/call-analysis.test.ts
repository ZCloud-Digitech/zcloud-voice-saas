import './helpers/system-context';
import fs from 'fs';
import path from 'path';
import { NextRequest } from 'next/server';
import { db } from '../lib/db';
import {
  analysisDeps,
  enqueueCallAnalysis,
  MAX_ATTEMPTS,
  processPendingCallAnalyses,
  runCallAnalysis,
  validateInsights,
  TranscriptLine,
} from '../services/call-analysis.service';
import { POST as callSession } from '../app/api/internal/call-session/route';

if (!process.env.WORKER_API_SECRET) {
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

const LINES: TranscriptLine[] = [
  { speaker: 'AGENT', message: 'Hello, Apex Dental Care. How can I help?' },
  { speaker: 'CUSTOMER', message: 'My tooth has been hurting for a week and I need a cleaning soon.' },
  { speaker: 'AGENT', message: 'I can book you tomorrow at 10 AM. Your appointment is confirmed for tomorrow at 10 AM.' },
  { speaker: 'CUSTOMER', message: 'That is a bit expensive for me but okay, thank you so much!' },
];

const GOOD_RAW = {
  leadScore: { value: 82, quote: 'I need a cleaning soon' },
  customerNeed: { value: 'Dental cleaning', quote: 'I need a cleaning soon' },
  painPoints: [
    { value: 'Tooth pain for a week', quote: 'My tooth has been hurting for a week' },
    { value: 'Invented pain', quote: 'I hate waiting rooms' }, // not in transcript
  ],
  objections: [{ value: 'Price', quote: 'That is a bit expensive for me' }],
  outcome: { value: 'APPOINTMENT_BOOKED', quote: 'Your appointment is confirmed for tomorrow at 10 AM.' },
  sentiment: { value: 'POSITIVE', quote: 'thank you so much!' },
};

async function main() {
  console.log('🔎 Post-call business intelligence tests...\n');

  // ---------- Pure validation
  const v = validateInsights(GOOD_RAW, LINES);
  assert(v.leadScore?.value === 82 && v.leadScore.quote === 'I need a cleaning soon', 'Lead score kept with its exact customer quote');
  assert(v.customerNeed?.value === 'Dental cleaning', 'Customer need kept with evidence');
  assert(v.painPoints.length === 1 && v.painPoints[0].value === 'Tooth pain for a week', 'Pain point with a fabricated quote is dropped');
  assert(v.objections.length === 1 && v.objections[0].value === 'Price', 'Objection kept with evidence');
  assert(v.outcome?.value === 'APPOINTMENT_BOOKED', 'Outcome evidenced by the agent confirmation is kept');
  assert(v.sentiment?.value === 'POSITIVE', 'Sentiment kept with customer evidence');

  const empty = validateInsights({}, LINES);
  assert(
    empty.leadScore === null && empty.customerNeed === null && empty.outcome === null && empty.sentiment === null &&
      empty.painPoints.length === 0 && empty.objections.length === 0,
    'No evidence => every field null/empty (no defaults)'
  );
  const bad = validateInsights(
    {
      leadScore: { value: 150, quote: 'I need a cleaning soon' },
      outcome: { value: 'RESOLVED', quote: 'Your appointment is confirmed' },
      sentiment: { value: 'NEUTRAL', quote: 'How can I help?' }, // agent words, not the customer's
      customerNeed: { value: 'Whitening', quote: 'I want whitening' }, // paraphrase/fabricated
    },
    LINES
  );
  assert(bad.leadScore === null, 'Out-of-range lead score is rejected');
  assert(bad.outcome === null, 'Outcome outside the allowed set (e.g. RESOLVED) is rejected');
  assert(bad.sentiment === null, 'Sentiment quoted from the agent instead of the customer is rejected');
  assert(bad.customerNeed === null, 'Need with a quote that is not in the transcript is rejected');

  // ---------- End-to-end through the call-session report (background job)
  const tenant = await db.tenant.findFirstOrThrow({ where: { name: 'Apex Dental Care' } });
  const agent = await db.agent.findFirstOrThrow({ where: { tenantId: tenant.id, status: 'ACTIVE' } });
  const generateCalls: string[] = [];
  analysisDeps.generate = async (tenantId, transcript) => {
    generateCalls.push(transcript);
    assert(tenantId === tenant.id, 'Analysis runs with the call tenant');
    return { raw: GOOD_RAW, model: 'gemini-3.5-flash-lite' };
  };
  const room = `bi_room_${Date.now()}`;
  const res = await callSession(
    new NextRequest('http://localhost/api/internal/call-session', {
      method: 'POST',
      headers: { authorization: `Bearer ${process.env.WORKER_API_SECRET}`, 'content-type': 'application/json' },
      body: JSON.stringify({
        tenantId: tenant.id,
        agentId: agent.id,
        roomName: room,
        durationSeconds: 90,
        transcripts: LINES.map((l, i) => ({ ...l, timestampOffsetMs: i * 1000 })),
      }),
    })
  );
  const body = await res.json();
  assert(res.status === 200 && body.data.analysisId, 'Call report queues a post-call analysis job');
  const callId = body.data.callId;
  const justSaved = await db.call.findUniqueOrThrow({ where: { id: callId } });
  assert(justSaved.intent !== 'Voice Telecaller Session' && justSaved.outcome !== 'RESOLVED', 'Call report no longer stamps default intent/outcome');

  for (let i = 0; i < 50; i++) {
    const job = await db.callAnalysis.findUnique({ where: { id: body.data.analysisId } });
    if (job?.status === 'COMPLETED' || job?.status === 'FAILED') break;
    await new Promise((r) => setTimeout(r, 100));
  }
  const job = await db.callAnalysis.findUniqueOrThrow({ where: { id: body.data.analysisId } });
  assert(job.status === 'COMPLETED' && job.model === 'gemini-3.5-flash-lite', 'Background job completed with gemini-3.5-flash-lite');
  assert(job.leadScore === 82 && job.outcome === 'APPOINTMENT_BOOKED' && job.sentiment === 'POSITIVE', 'Structured fields stored on the analysis');
  const stored = JSON.parse(job.resultJson || '{}');
  assert(stored.painPoints.length === 1 && stored.objections[0].quote === 'That is a bit expensive for me', 'Stored JSON keeps exact quotes and drops fabricated ones');
  const callAfter = await db.call.findUniqueOrThrow({ where: { id: callId } });
  assert(callAfter.outcome === 'APPOINTMENT_BOOKED' && callAfter.sentiment === 'POSITIVE' && callAfter.intent === 'Dental cleaning', 'Call outcome/sentiment/intent come from evidence');
  assert(generateCalls[0].startsWith('AGENT: Hello'), 'Transcript sent in order with speaker labels');

  // ---------- No evidence => Call fields stay null (never RESOLVED / NEUTRAL)
  analysisDeps.generate = async () => ({ raw: { outcome: { value: 'APPOINTMENT_BOOKED', quote: 'made up words' } }, model: 'gemini-3.5-flash-lite' });
  const call2 = await db.call.create({ data: { tenantId: tenant.id, callerNumber: '+919800000000', status: 'COMPLETED' } as any });
  await db.callTranscript.createMany({ data: [{ callId: call2.id, speaker: 'CUSTOMER', message: 'hello?', timestampOffsetMs: 0 }] });
  const job2 = await enqueueCallAnalysis(tenant.id, call2.id);
  assert((await runCallAnalysis(job2.id)) === 'COMPLETED', 'Analysis without evidence still completes');
  const call2After = await db.call.findUniqueOrThrow({ where: { id: call2.id } });
  assert(call2After.outcome === null && call2After.sentiment === null && call2After.intent === null, 'No evidence => outcome, sentiment and intent are null, not defaults');

  // ---------- Failures are recorded and retried up to MAX_ATTEMPTS
  analysisDeps.generate = async () => { throw new Error('Gemini 503'); };
  const call3 = await db.call.create({ data: { tenantId: tenant.id, callerNumber: '+919800000001', status: 'COMPLETED' } as any });
  await db.callTranscript.createMany({ data: [{ callId: call3.id, speaker: 'CUSTOMER', message: 'I want to book a cleaning', timestampOffsetMs: 0 }] });
  const job3 = await enqueueCallAnalysis(tenant.id, call3.id);
  for (let i = 0; i < MAX_ATTEMPTS + 2; i++) await processPendingCallAnalyses(50, tenant.id);
  const job3After = await db.callAnalysis.findUniqueOrThrow({ where: { id: job3.id } });
  assert(job3After.status === 'FAILED' && job3After.attempts === MAX_ATTEMPTS && /503/.test(job3After.error || ''), 'Failed analysis is retried at most 3 times and keeps the error');
  const again = await enqueueCallAnalysis(tenant.id, call3.id);
  assert(again.id === job3.id, 'Enqueue is idempotent per call');

  await db.usageRecord.deleteMany({ where: { callId } });
  await db.call.deleteMany({ where: { id: { in: [callId, call2.id, call3.id] } } });
  console.log('\n🎉 All post-call business intelligence tests PASSED!');
}

main()
  .catch((e) => {
    console.error('Fatal test error:', e);
    process.exit(1);
  })
  .finally(() => db.$disconnect());
