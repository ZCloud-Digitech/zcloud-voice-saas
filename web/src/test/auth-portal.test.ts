import './helpers/system-context';
import fs from 'fs';
import path from 'path';
import { NextRequest } from 'next/server';
import { db } from '../lib/db';
import { runAsTenant } from '../lib/request-context';
import { signSessionToken } from '../lib/auth';
import { googleDeps } from '../lib/google-oauth';
import { POST as signup } from '../app/api/auth/signup/route';
import { POST as login } from '../app/api/auth/login/route';
import { POST as hqLogin } from '../app/api/hq-admin/login/route';
import { GET as googleStart } from '../app/api/auth/google/start/route';
import { GET as googleCallback } from '../app/api/auth/google/callback/route';
import { middleware } from '../middleware';

if (!process.env.JWT_SECRET) {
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

const BASE = 'http://localhost:3000';
const run = Date.now().toString(36);
const emails: string[] = [];

function jsonReq(url: string, body: any) {
  return new NextRequest(`${BASE}${url}`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
}

function sessionCookie(res: Response): string | null {
  const raw = res.headers.get('set-cookie') || '';
  const m = raw.match(/zca_session=([^;]+)/);
  return m && m[1] ? m[1] : null;
}

async function googleRoundTrip(mode: 'login' | 'signup', extra = '') {
  const start = await googleStart(new NextRequest(`${BASE}/api/auth/google/start?mode=${mode}${extra}`));
  const location = start.headers.get('location') || '';
  const stateCookie = (start.headers.get('set-cookie') || '').match(/zca_google_oauth=([^;]+)/)?.[1] || '';
  const state = new URL(location).searchParams.get('state') || '';
  return { start, location, stateCookie, state };
}

function callbackReq(stateCookie: string, state: string, code = 'auth-code') {
  return new NextRequest(`${BASE}/api/auth/google/callback?code=${code}&state=${encodeURIComponent(state)}`, {
    headers: { cookie: `zca_google_oauth=${stateCookie}` },
  });
}

async function main() {
  console.log('🔎 Signup, Google OAuth and HQ admin portal tests...\n');

  // ---------------------------------------------------------------- 1. Public signup isolation
  const emailA = `owner-a-${run}@example.com`;
  const emailB = `owner-b-${run}@example.com`;
  emails.push(emailA, emailB);
  const resA = await signup(jsonReq('/api/auth/signup', { businessName: `Clinic A ${run}`, email: emailA, password: 'secret-pass-1' }));
  const resB = await signup(jsonReq('/api/auth/signup', { businessName: `Clinic B ${run}`, email: emailB, password: 'secret-pass-2', country: 'US' }));
  const bodyA = await resA.json();
  const bodyB = await resB.json();
  assert(resA.status === 200 && resB.status === 200 && sessionCookie(resA) && sessionCookie(resB), 'Two businesses sign up and each gets a session');
  const tA = bodyA.data.session.tenantId;
  const tB = bodyB.data.session.tenantId;
  assert(tA && tB && tA !== tB && bodyA.data.session.tenantRole === 'OWNER', 'Each signup gets its own tenant with the user as OWNER');

  const tenantA = await db.tenant.findUniqueOrThrow({ where: { id: tA } });
  const tenantB = await db.tenant.findUniqueOrThrow({ where: { id: tB } });
  assert(tenantA.country === 'IN' && tenantA.timezone === 'Asia/Kolkata', 'Default country/timezone is India / Asia/Kolkata');
  assert(tenantB.country === 'US' && tenantB.timezone === 'America/New_York', 'Chosen country sets its timezone');
  const profileA = await db.clinicProfile.findUniqueOrThrow({ where: { tenantId: tA } });
  assert(/112/.test(profileA.emergencyInstruction || '') && !profileA.phone, 'India emergency numbers and no invented phone number');

  const agentsA = await runAsTenant(tA, () => db.agent.findMany({ include: { versions: true } }));
  assert(agentsA.length === 1 && agentsA[0].tenantId === tA && agentsA[0].versions[0]?.isPublished, 'Tenant A has exactly its own published default voice agent');
  const crossA = await runAsTenant(tA, () => db.agent.findMany({ where: { tenantId: tB } }));
  assert(crossA.length === 0, "Tenant A's scope cannot read tenant B's agent");
  const membersB = await runAsTenant(tB, () => db.tenantMember.findMany());
  assert(membersB.length === 1 && membersB[0].tenantId === tB, 'Tenant B sees only its own membership');

  const dup = await signup(jsonReq('/api/auth/signup', { businessName: 'Dup', email: emailA.toUpperCase(), password: 'secret-pass-1' }));
  assert(dup.status === 409, 'Duplicate email (any case) is rejected with 409');
  const weak = await signup(jsonReq('/api/auth/signup', { businessName: 'Weak Co', email: `weak-${run}@example.com`, password: 'short' }));
  assert(weak.status === 400, 'Weak password is rejected');
  const adminDup = await signup(jsonReq('/api/auth/signup', { businessName: 'Sneaky', email: 'admin@zcallagent.ai', password: 'secret-pass-1' }));
  assert(adminDup.status === 409, 'A platform admin email cannot be used for a tenant signup');

  // ---------------------------------------------------------------- 2. Google OAuth
  delete process.env.GOOGLE_CLIENT_ID;
  delete process.env.GOOGLE_CLIENT_SECRET;
  const off = await googleStart(new NextRequest(`${BASE}/api/auth/google/start?mode=login`));
  assert(off.status === 302 && (off.headers.get('location') || '').includes('error=google_not_configured'), 'Without credentials Google sign-in reports not configured');

  process.env.GOOGLE_CLIENT_ID = 'test-client-id.apps.googleusercontent.com';
  process.env.GOOGLE_CLIENT_SECRET = 'test-client-secret';
  let exchanged: { code: string; verifier: string } | null = null;
  let profile: any = null;
  googleDeps.exchangeCode = async (code: string, verifier: string) => {
    exchanged = { code, verifier };
    return { access_token: 'google-access-token' };
  };
  googleDeps.fetchUserInfo = async () => profile;

  const g1 = await googleRoundTrip('signup', `&businessName=${encodeURIComponent(`Google Clinic ${run}`)}&country=IN`);
  const loc = new URL(g1.location);
  assert(loc.host === 'accounts.google.com' && loc.searchParams.get('code_challenge_method') === 'S256', 'Start redirects to Google with PKCE');
  assert(loc.searchParams.get('redirect_uri')?.endsWith('/api/auth/google/callback') && g1.stateCookie && g1.state, 'State cookie and callback redirect URI are set');

  const gEmail = `g-${run}@gmail.com`;
  emails.push(gEmail);
  profile = { sub: `google-sub-${run}`, email: gEmail, email_verified: true, name: 'Asha Kumar', given_name: 'Asha' };
  const cb1 = await googleCallback(callbackReq(g1.stateCookie, g1.state));
  assert(cb1.status === 302 && new URL(cb1.headers.get('location')!).pathname === '/app' && sessionCookie(cb1), 'First Google sign-in provisions a tenant and signs in');
  assert(exchanged !== null && (exchanged as any).verifier.length > 40, 'The PKCE verifier from the state cookie is used for the token exchange');
  const gUser = await db.user.findUniqueOrThrow({ where: { email: gEmail }, include: { memberships: { include: { tenant: true } } } });
  assert(gUser.googleSubject === profile.sub && gUser.memberships.length === 1 && gUser.memberships[0].tenant.name === `Google Clinic ${run}`, 'Google user is OWNER of the new tenant named on the signup form');

  const g2 = await googleRoundTrip('login');
  const cb2 = await googleCallback(callbackReq(g2.stateCookie, g2.state));
  const tenantsForG = await db.tenantMember.count({ where: { userId: gUser.id } });
  assert(cb2.status === 302 && sessionCookie(cb2) && tenantsForG === 1, 'Second Google sign-in logs into the same account (no new tenant)');

  profile = { sub: `google-sub-link-${run}`, email: emailA, email_verified: true, name: 'Owner A' };
  const g3 = await googleRoundTrip('login');
  const cb3 = await googleCallback(callbackReq(g3.stateCookie, g3.state));
  const linked = await db.user.findUniqueOrThrow({ where: { email: emailA } });
  const tokenA = sessionCookie(cb3);
  assert(cb3.status === 302 && linked.googleSubject === profile.sub && tokenA, 'Existing email/password account is linked to Google and logged in');

  const g4 = await googleRoundTrip('login');
  const bad = await googleCallback(callbackReq(g4.stateCookie, 'forged-state'));
  assert((bad.headers.get('location') || '').includes('error=google_state_invalid') && !sessionCookie(bad), 'State mismatch is rejected without a session');
  const noCookie = await googleCallback(new NextRequest(`${BASE}/api/auth/google/callback?code=x&state=${g4.state}`));
  assert((noCookie.headers.get('location') || '').includes('error=google_state_invalid'), 'Missing state cookie is rejected');

  profile = { sub: `google-sub-unverified-${run}`, email: `unverified-${run}@example.com`, email_verified: false };
  const g5 = await googleRoundTrip('login');
  const cb5 = await googleCallback(callbackReq(g5.stateCookie, g5.state));
  assert((cb5.headers.get('location') || '').includes('error=google_email_unverified') && !sessionCookie(cb5), 'Unverified Google email is rejected');
  assert((await db.user.count({ where: { email: profile.email } })) === 0, 'No account is created for an unverified email');

  profile = { sub: `google-sub-admin-${run}`, email: 'admin@zcallagent.ai', email_verified: true };
  const g6 = await googleRoundTrip('login');
  const cb6 = await googleCallback(callbackReq(g6.stateCookie, g6.state));
  assert((cb6.headers.get('location') || '').includes('error=google_account_not_allowed') && !sessionCookie(cb6), 'Platform admin email cannot sign in through Google on the public site');

  // ---------------------------------------------------------------- 3. Admin portal separation
  const adminOnPublic = await login(jsonReq('/api/auth/login', { email: 'admin@zcallagent.ai', password: 'Password123!' }));
  assert(adminOnPublic.status === 401 && !sessionCookie(adminOnPublic), 'Admin credentials do not work on the public /auth/login API');
  const ownerOnHq = await hqLogin(jsonReq('/api/hq-admin/login', { email: 'owner@apexdental.com', password: 'Password123!' }));
  assert(ownerOnHq.status === 401 && !sessionCookie(ownerOnHq), 'Tenant credentials are rejected by /hq-admin login');
  const adminOnHq = await hqLogin(jsonReq('/api/hq-admin/login', { email: 'admin@zcallagent.ai', password: 'Password123!' }));
  const adminBody = await adminOnHq.json();
  const adminToken = sessionCookie(adminOnHq);
  assert(adminOnHq.status === 200 && adminBody.data.redirectUrl === '/admin' && adminToken, 'Platform admin signs in at /hq-admin and is sent to /admin');
  const ownerPublic = await login(jsonReq('/api/auth/login', { email: emailB, password: 'secret-pass-2' }));
  const ownerToken = sessionCookie(ownerPublic);
  assert(ownerPublic.status === 200 && ownerToken, 'Tenant owner signs in on the public login');

  const mw = (url: string, token?: string | null) =>
    middleware(new NextRequest(`${BASE}${url}`, { headers: token ? { cookie: `zca_session=${token}` } : {} }));
  const anon = await mw('/admin');
  assert(anon.status === 302 && new URL(anon.headers.get('location')!).pathname === '/hq-admin/login', 'Anonymous /admin redirects to /hq-admin/login');
  const tenantAdmin = await mw('/admin/clients', ownerToken);
  assert(tenantAdmin.status === 404, 'A signed-in tenant user gets 404 on /admin');
  const tenantApi = await mw('/api/admin/tenants', ownerToken);
  const anonApi = await mw('/api/admin/tenants');
  assert(tenantApi.status === 404 && anonApi.status === 404, '/api/admin returns 404 for tenants and anonymous callers');
  const okAdmin = await mw('/admin', adminToken);
  assert(okAdmin.status === 200 && okAdmin.headers.get('x-middleware-next') === '1', 'Platform admin passes through to /admin');
  const forged = signSessionToken({ userId: 'x', email: 'x', name: 'x', isPlatformUser: true, platformRole: 'SUPER_ADMIN' } as any).replace(/.$/, (c) => (c === 'A' ? 'B' : 'A'));
  const forgedRes = await mw('/admin', forged);
  assert(forgedRes.status === 302, 'A tampered admin token is not accepted');

  const loginPage = fs.readFileSync(path.resolve(__dirname, '../app/auth/login/page.tsx'), 'utf8');
  const landing = fs.readFileSync(path.resolve(__dirname, '../app/page.tsx'), 'utf8');
  assert(!/Password123|admin@|platform|hq-admin|Super Admin/i.test(loginPage), 'Public login page has no admin hints or demo credentials');
  assert(!/Password123|admin@zcallagent|Platform Admin Console/.test(landing), 'Landing page has no admin link or demo credentials');
  assert(loginPage.includes('/auth/signup') && loginPage.includes('/api/auth/google/start'), 'Login page links to signup and Google');

  console.log('\n🎉 All signup / Google OAuth / HQ admin tests PASSED!');
}

main()
  .catch((e) => {
    console.error('Fatal test error:', e);
    process.exitCode = 1;
  })
  .finally(async () => {
    const users = await db.user.findMany({ where: { email: { in: emails } }, include: { memberships: true } });
    const tenantIds = users.flatMap((u) => u.memberships.map((m) => m.tenantId));
    await db.tenant.deleteMany({ where: { id: { in: tenantIds } } });
    await db.user.deleteMany({ where: { id: { in: users.map((u) => u.id) } } });
    await db.$disconnect();
  });
