/**
 * Fails (exit 1) if DATABASE_URL connects as a role that can bypass row-level security
 * (superuser, BYPASSRLS, or owner of an RLS table). Use in CI/CD before switching traffic.
 *   npm run db:check-role
 */
import { PrismaClient } from '@prisma/client';
import { checkConnectionRole } from '../src/lib/db-app-role';

const client = new PrismaClient();
checkConnectionRole(client)
  .then((check) => {
    if (check.ok) {
      console.log(`✅ ${check.role}: row-level security is enforced for this connection.`);
    } else {
      console.error(`❌ ${check.role}:`, check.problems.join('; '));
      process.exitCode = 1;
    }
  })
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  })
  .finally(() => client.$disconnect());
