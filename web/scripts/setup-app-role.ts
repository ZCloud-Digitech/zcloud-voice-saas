/**
 * Creates / updates the least-privilege application role `zcloud_app_user`.
 * Run AFTER `prisma migrate deploy`, as the database owner (the role that runs migrations):
 *
 *   MIGRATION_DATABASE_URL="postgresql://zcloud:<owner-pw>@db:5432/zcloud_receptionist" \
 *   APP_DB_PASSWORD="<long random password>" \
 *   npm run db:setup-app-role
 *
 * Then point the app at it:
 *   DATABASE_URL="postgresql://zcloud_app_user:<APP_DB_PASSWORD>@db:5432/zcloud_receptionist?schema=public"
 * and check with `npm run db:check-role`.
 */
import { PrismaClient } from '@prisma/client';
import { APP_ROLE, checkConnectionRole, setupAppRole } from '../src/lib/db-app-role';

async function main() {
  const adminUrl = process.env.MIGRATION_DATABASE_URL;
  const password = process.env.APP_DB_PASSWORD;
  if (!adminUrl || !password) {
    console.error('Set MIGRATION_DATABASE_URL (owner connection) and APP_DB_PASSWORD.');
    process.exit(1);
  }
  const admin = new PrismaClient({ datasourceUrl: adminUrl });
  try {
    await setupAppRole(admin, password);
    console.log(`✅ Role ${APP_ROLE} is ready (NOSUPERUSER, NOBYPASSRLS, data-only grants).`);
  } finally {
    await admin.$disconnect();
  }

  const appUrl = new URL(adminUrl);
  appUrl.username = APP_ROLE;
  appUrl.password = encodeURIComponent(password);
  const app = new PrismaClient({ datasourceUrl: appUrl.toString() });
  try {
    const check = await checkConnectionRole(app);
    if (!check.ok) {
      console.error('❌ Role check failed:', check.problems);
      process.exit(1);
    }
    console.log(`✅ Verified: connecting as ${check.role} cannot bypass row-level security.`);
  } finally {
    await app.$disconnect();
  }
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
