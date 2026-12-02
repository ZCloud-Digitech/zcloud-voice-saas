/**
 * Next.js server start hook. Runs once per server process (Node runtime only).
 *  1. In production, refuses to start if DATABASE_URL can bypass row-level security
 *     (superuser / BYPASSRLS / table owner). Override only for emergencies with
 *     ALLOW_PRIVILEGED_DB_ROLE=true.
 *  2. Starts the post-call analysis retry loop (every 5 minutes by default).
 */
export async function register() {
  if (process.env.NEXT_RUNTIME === 'nodejs') {
    if (process.env.NODE_ENV === 'production' && process.env.ALLOW_PRIVILEGED_DB_ROLE !== 'true') {
      const { db } = await import('./lib/db');
      const { checkConnectionRole } = await import('./lib/db-app-role');
      const check = await checkConnectionRole(db);
      if (!check.ok) {
        throw new Error(
          `Refusing to start: database role "${check.role}" does not enforce row-level security: ` +
            `${check.problems.join('; ')}. Connect as zcloud_app_user (npm run db:setup-app-role).`
        );
      }
    }

    const { startCallAnalysisScheduler } = await import('./lib/call-analysis-scheduler');
    startCallAnalysisScheduler();
  }
}
