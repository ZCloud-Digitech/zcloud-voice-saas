/**
 * External trigger for post-call analysis retries, for deployments that prefer a separate
 * cron container / systemd timer / Kubernetes CronJob over the in-process scheduler.
 *
 *   CONTROL_PLANE_URL=https://app.example.com WORKER_API_SECRET=... npx tsx scripts/call-analysis-cron.ts
 *        -> one POST to /api/internal/call-analysis/process, exit code 0/1 (use with cron)
 *   ... npx tsx scripts/call-analysis-cron.ts --loop
 *        -> repeats every CALL_ANALYSIS_INTERVAL_MS (default 5 minutes) until stopped
 *
 * If you use this, set CALL_ANALYSIS_SCHEDULER=off on the web app (running both is safe,
 * just redundant: jobs are claimed atomically).
 */

const baseUrl = (process.env.CONTROL_PLANE_URL || 'http://localhost:3000').replace(/\/+$/, '');
const secret = process.env.WORKER_API_SECRET;
const intervalMs = Math.max(Number(process.env.CALL_ANALYSIS_INTERVAL_MS || 300000), 10000);

async function triggerOnce(): Promise<boolean> {
  if (!secret) {
    console.error('[call-analysis-cron] WORKER_API_SECRET is not set');
    return false;
  }
  try {
    const res = await fetch(`${baseUrl}/api/internal/call-analysis/process`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${secret}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ limit: 25 }),
      signal: AbortSignal.timeout(120000),
    });
    const body: any = await res.json().catch(() => ({}));
    if (!res.ok || !body.success) {
      console.error(`[call-analysis-cron] HTTP ${res.status}`, body?.error || '');
      return false;
    }
    console.log(`[call-analysis-cron] processed ${body.data.processed} job(s)`);
    return true;
  } catch (err: any) {
    console.error('[call-analysis-cron] request failed:', err?.message || err);
    return false;
  }
}

async function main() {
  if (!process.argv.includes('--loop')) {
    process.exit((await triggerOnce()) ? 0 : 1);
  }
  console.log(`[call-analysis-cron] looping every ${intervalMs / 1000}s against ${baseUrl}`);
  // eslint-disable-next-line no-constant-condition
  while (true) {
    await triggerOnce();
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}

void main();
