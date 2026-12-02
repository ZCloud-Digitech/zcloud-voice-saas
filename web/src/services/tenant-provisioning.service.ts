import { randomBytes } from 'crypto';
import { db } from '@/lib/db';
import { runAsSystem } from '@/lib/request-context';
import { hashPassword } from '@/lib/auth';
import { DEFAULT_STT_PROVIDER, DEFAULT_VOICE_ID, DEFAULT_VOICE_LANGUAGE, DEFAULT_VOICE_PROVIDER, PRIMARY_LLM_MODEL } from '@/lib/models';
import { DEFAULT_COUNTRY, isValidTimezone, resolveTenantLocale } from '@/lib/tenant-locale';
import { AuthSession } from '@/types';

/**
 * Self-serve tenant provisioning, shared by email/password signup and Google sign-up.
 * One transaction creates an isolated Tenant, its OWNER user + membership, settings,
 * subscription, clinic profile, business hours and a published default voice agent.
 * Runs as system (the tenant does not exist yet, so there is no tenant scope to bind).
 */

export class ProvisioningError extends Error {
  constructor(message: string, public code: string, public statusCode = 400) {
    super(message);
  }
}

export interface ProvisionInput {
  businessName: string;
  email: string;
  ownerName?: string;
  /** Plain password (email signup). Omit for Google sign-up: an unusable random hash is stored. */
  password?: string;
  googleSubject?: string;
  avatarUrl?: string | null;
  country?: string | null;
  timezone?: string | null;
}

export interface ProvisionResult {
  userId: string;
  tenantId: string;
  agentId: string;
  session: AuthSession;
}

export function normalizeEmail(email: string): string {
  return (email || '').trim().toLowerCase();
}

export function validateSignup(input: ProvisionInput): void {
  const email = normalizeEmail(input.email);
  if (!input.businessName || input.businessName.trim().length < 2) {
    throw new ProvisioningError('Business name is required.', 'VALIDATION_ERROR');
  }
  if (input.businessName.trim().length > 120) {
    throw new ProvisioningError('Business name is too long.', 'VALIDATION_ERROR');
  }
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    throw new ProvisioningError('A valid email address is required.', 'VALIDATION_ERROR');
  }
  if (!input.googleSubject) {
    if (!input.password || input.password.length < 8) {
      throw new ProvisioningError('Password must be at least 8 characters long.', 'WEAK_PASSWORD');
    }
  }
}

export async function provisionTenant(input: ProvisionInput): Promise<ProvisionResult> {
  validateSignup(input);
  const email = normalizeEmail(input.email);
  const businessName = input.businessName.trim();
  const ownerName = (input.ownerName || '').trim() || email.split('@')[0];

  // Country/timezone: India by default; an explicit valid timezone wins over the country default.
  const locale = resolveTenantLocale({ country: input.country || DEFAULT_COUNTRY, timezone: null });
  const timezone = isValidTimezone(input.timezone) ? (input.timezone as string) : locale.timezone;
  const passwordHash = await hashPassword(input.password || randomBytes(32).toString('hex'));

  return runAsSystem(async () => {
    const [existingUser, platformUser] = await Promise.all([
      db.user.findUnique({ where: { email }, select: { id: true } }),
      db.platformUser.findUnique({ where: { email }, select: { id: true } }),
    ]);
    if (existingUser || platformUser) {
      throw new ProvisioningError('An account with this email already exists. Please log in.', 'EMAIL_ALREADY_EXISTS', 409);
    }

    const plan = (await db.plan.findFirst({ where: { code: 'STARTER' } })) || (await db.plan.findFirst());

    const created = await db.$transaction(async (tx) => {
      const user = await tx.user.create({
        data: {
          email,
          name: ownerName,
          passwordHash,
          status: 'ACTIVE',
          googleSubject: input.googleSubject || null,
          avatarUrl: input.avatarUrl || null,
        },
      });
      const tenant = await tx.tenant.create({
        data: {
          name: businessName,
          email,
          country: locale.country,
          timezone,
          industry: 'Healthcare / Clinic',
          status: 'TRIAL',
          planId: plan?.id || null,
        },
      });
      await tx.tenantMember.create({ data: { tenantId: tenant.id, userId: user.id, role: 'OWNER' } });
      await tx.tenantSetting.create({
        data: {
          tenantId: tenant.id,
          recordCalls: true,
          autoTranscribe: true,
          aiSummaryEnabled: true,
          retentionDays: 90,
          notificationEmail: email,
        },
      });
      if (plan) {
        const now = new Date();
        const periodEnd = new Date(now);
        periodEnd.setMonth(periodEnd.getMonth() + 1);
        await tx.tenantSubscription.create({
          data: { tenantId: tenant.id, planId: plan.id, status: 'ACTIVE', currentPeriodStart: now, currentPeriodEnd: periodEnd },
        });
      }
      await tx.clinicProfile.create({
        data: {
          tenantId: tenant.id,
          clinicName: businessName,
          email,
          timezone,
          emergencyInstruction: locale.emergencyInstruction,
        },
      });
      for (const day of ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']) {
        const closed = day === 'sunday';
        await tx.businessHours.create({
          data: { tenantId: tenant.id, dayOfWeek: day, openTime: closed ? '00:00' : '09:00', closeTime: closed ? '00:00' : '18:00', closed },
        });
      }
      const agent = await tx.agent.create({
        data: { tenantId: tenant.id, name: `${businessName} Assistant`, type: 'APPOINTMENT_BOOKING', status: 'ACTIVE' },
      });
      const version = await tx.agentVersion.create({
        data: {
          agentId: agent.id,
          versionNumber: 1,
          prompt: `You are the official AI receptionist for ${businessName}.\nAnswer caller questions politely, use the configured hours and services, and schedule appointments.`,
          greeting: `Hello! Thank you for calling ${businessName}. How can I help you today?`,
          closingMessage: `Thank you for calling ${businessName}. Have a wonderful day!`,
          voiceProvider: DEFAULT_VOICE_PROVIDER,
          voiceId: DEFAULT_VOICE_ID,
          voiceLanguage: DEFAULT_VOICE_LANGUAGE,
          aiModel: PRIMARY_LLM_MODEL,
          llmProvider: 'gemini',
          sttProvider: DEFAULT_STT_PROVIDER,
          temperature: 0.7,
          isPublished: true,
          publishedAt: new Date(),
        },
      });
      await tx.agent.update({ where: { id: agent.id }, data: { currentVersionId: version.id } });
      await tx.auditLog.create({
        data: {
          tenantId: tenant.id,
          actorId: user.id,
          actorEmail: email,
          actorType: 'TENANT_MEMBER',
          action: input.googleSubject ? 'TENANT_SIGNUP_GOOGLE' : 'TENANT_SIGNUP_COMPLETED',
          resource: 'auth',
          changes: '{}',
        },
      });
      return { user, tenant, agent };
    });

    return {
      userId: created.user.id,
      tenantId: created.tenant.id,
      agentId: created.agent.id,
      session: {
        userId: created.user.id,
        email: created.user.email,
        name: created.user.name,
        isPlatformUser: false,
        tenantId: created.tenant.id,
        tenantName: created.tenant.name,
        tenantRole: 'OWNER',
      } as AuthSession,
    };
  });
}

/** Session for an existing tenant user (first membership). Null when the user has none. */
export async function tenantSessionForUser(userId: string): Promise<AuthSession | null> {
  return runAsSystem(async () => {
    const user = await db.user.findUnique({
      where: { id: userId },
      include: { memberships: { include: { tenant: true }, orderBy: { createdAt: 'asc' }, take: 1 } },
    });
    const membership = user?.memberships[0];
    if (!user || !membership || user.status !== 'ACTIVE') return null;
    return {
      userId: user.id,
      email: user.email,
      name: user.name,
      isPlatformUser: false,
      tenantId: membership.tenantId,
      tenantName: membership.tenant.name,
      tenantRole: membership.role as any,
    };
  });
}
