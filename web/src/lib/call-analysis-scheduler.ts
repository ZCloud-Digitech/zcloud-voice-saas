import { processPendingCallAnalyses } from '@/services/call-analysis.service';

/**
 * In-process retry loop for post-call analysis jobs.
 *
 * Started once per Node server process from src/instrumentation.ts. Every interval it drains
 * PENDING / FAILED jobs (each job is claimed atomically, max 3 attempts), so several app
 * instances can run it at the same time without double-processing.
 *
 * Env:
 *   CALL_ANALYSIS_SCHEDULER   "off" disables it (e.g. when an external cron calls
 *                             POST /api/internal/call-analysis/process instead). Default: on.
 *   CALL_ANALYSIS_INTERVAL_MS default 300000 (5 minutes), minimum 10000.
 */

const DEFAULT_INTERVAL_MS = 5 * 60 * 1000;

interface SchedulerState {
  timer: ReturnType<typeof setInterval> | null;
  running: boolean;
}

const globalKey = '__zcloudCallAnalysisScheduler';
const state: SchedulerState = ((globalThis as any)[globalKey] ||= { timer: null, running: false });

export const schedulerDeps = {
  process: (limit: number) => processPendingCallAnalyses(limit),
};

/** One sweep; skipped if the previous sweep in this process is still running. */
export async function runCallAnalysisSweep(limit = 25): Promise<number> {
  if (state.running) return 0;
  state.running = true;
  try {
    const results = await schedulerDeps.process(limit);
    const count = Object.keys(results).length;
    if (count > 0) console.log(`[call-analysis-scheduler] processed ${count} job(s)`, results);
    return count;
  } catch (err) {
    console.warn('[call-analysis-scheduler] sweep failed:', err);
    return 0;
  } finally {
    state.running = false;
  }
}

export function startCallAnalysisScheduler(intervalMs?: number): boolean {
  if (state.timer) return false; // already started in this process (dev hot reload)
  if ((process.env.CALL_ANALYSIS_SCHEDULER || '').toLowerCase() === 'off') return false;
  const configured = Number(intervalMs ?? process.env.CALL_ANALYSIS_INTERVAL_MS ?? DEFAULT_INTERVAL_MS);
  const every = Number.isFinite(configured) ? Math.max(configured, intervalMs !== undefined ? 1 : 10_000) : DEFAULT_INTERVAL_MS;
  state.timer = setInterval(() => void runCallAnalysisSweep(), every);
  state.timer.unref?.(); // never keeps the process alive on its own
  console.log(`[call-analysis-scheduler] started, every ${Math.round(every / 1000)}s`);
  return true;
}

export function stopCallAnalysisScheduler(): void {
  if (state.timer) clearInterval(state.timer);
  state.timer = null;
}
