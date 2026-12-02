import { db } from '@/lib/db';
import { runAsSystem } from '@/lib/request-context';
import { GoogleProfile, OAuthStatePayload } from '@/lib/google-oauth';
import { AuthSession } from '@/types';
import {
  normalizeEmail,
  provisionTenant,
  ProvisioningError,
  tenantSessionForUser,
} from '@/services/tenant-provisioning.service';

export class GoogleSignInError extends Error {
  constructor(message: string, public code: string) {
    super(message);
  }
}

/**
 * Turns a verified Google profile into a tenant session:
 *  1. known Google account (sub)      -> log in
 *  2. existing user with that email   -> link the Google account, log in
 *  3. platform admin email            -> refused (admins sign in at the HQ portal only)
 *  4. otherwise                        -> provision a new isolated tenant (first sign-in)
 */
export async function completeGoogleSignIn(
  profile: GoogleProfile,
  prefs: Pick<OAuthStatePayload, 'businessName' | 'country' | 'timezone'>
): Promise<{ session: AuthSession; created: boolean }> {
  if (!profile.email_verified) {
    throw new GoogleSignInError('Your Google email address is not verified.', 'GOOGLE_EMAIL_UNVERIFIED');
  }
  const email = normalizeEmail(profile.email);

  const { bySub, byEmail, platform } = await runAsSystem(async () => ({
    bySub: await db.user.findUnique({ where: { googleSubject: profile.sub }, select: { id: true } }),
    byEmail: await db.user.findUnique({ where: { email }, select: { id: true, googleSubject: true } }),
    platform: await db.platformUser.findUnique({ where: { email }, select: { id: true } }),
  }));

  if (platform) {
    throw new GoogleSignInError('This account cannot sign in here.', 'GOOGLE_ACCOUNT_NOT_ALLOWED');
  }

  let userId: string | null = bySub?.id || null;
  if (!userId && byEmail) {
    if (byEmail.googleSubject && byEmail.googleSubject !== profile.sub) {
      throw new GoogleSignInError('This email is linked to a different Google account.', 'GOOGLE_ACCOUNT_MISMATCH');
    }
    await runAsSystem(() =>
      db.user.update({ where: { id: byEmail.id }, data: { googleSubject: profile.sub } })
    );
    userId = byEmail.id;
  }

  if (userId) {
    const session = await tenantSessionForUser(userId);
    if (!session) throw new GoogleSignInError('Your account has no active organization.', 'NO_TENANT_ASSIGNED');
    return { session, created: false };
  }

  const fallbackName = profile.given_name || profile.name || email.split('@')[0];
  try {
    const result = await provisionTenant({
      businessName: prefs.businessName || `${fallbackName}'s Business`,
      email,
      ownerName: profile.name || fallbackName,
      googleSubject: profile.sub,
      avatarUrl: profile.picture || null,
      country: prefs.country,
      timezone: prefs.timezone,
    });
    return { session: result.session, created: true };
  } catch (err) {
    if (err instanceof ProvisioningError) throw new GoogleSignInError(err.message, err.code);
    throw err;
  }
}
