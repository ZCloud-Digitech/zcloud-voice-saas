'use client';

import { useMemo, useState, Suspense } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { AuthShell, Divider, ErrorBox, ERROR_MESSAGES, Field, GoogleButton } from '../auth-ui';

const COUNTRIES = [
  { code: 'IN', name: 'India (+91)', timezone: 'Asia/Kolkata' },
  { code: 'AE', name: 'United Arab Emirates (+971)', timezone: 'Asia/Dubai' },
  { code: 'SG', name: 'Singapore (+65)', timezone: 'Asia/Singapore' },
  { code: 'GB', name: 'United Kingdom (+44)', timezone: 'Europe/London' },
  { code: 'US', name: 'United States (+1)', timezone: 'America/New_York' },
  { code: 'CA', name: 'Canada (+1)', timezone: 'America/Toronto' },
  { code: 'AU', name: 'Australia (+61)', timezone: 'Australia/Sydney' },
];

const TIMEZONES = [
  'Asia/Kolkata', 'Asia/Dubai', 'Asia/Singapore', 'Europe/London', 'America/New_York',
  'America/Chicago', 'America/Los_Angeles', 'America/Toronto', 'Australia/Sydney',
];

function SignupForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [businessName, setBusinessName] = useState('');
  const [country, setCountry] = useState('IN');
  const [timezone, setTimezone] = useState('Asia/Kolkata');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(
    params.get('error') ? ERROR_MESSAGES[params.get('error') as string] || 'Sign-up failed. Please try again.' : null
  );

  const googleHref = useMemo(() => {
    const q = new URLSearchParams({ mode: 'signup', country, timezone });
    if (businessName.trim()) q.set('businessName', businessName.trim());
    return `/api/auth/google/start?${q.toString()}`;
  }, [businessName, country, timezone]);

  const onCountry = (code: string) => {
    setCountry(code);
    const match = COUNTRIES.find((c) => c.code === code);
    if (match) setTimezone(match.timezone);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const res = await fetch('/api/auth/signup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ businessName, country, timezone, email, password }),
      });
      const data = await res.json();
      if (!res.ok || !data.success) throw new Error(data.error?.message || 'Sign-up failed.');
      router.push(data.data.redirectUrl);
      router.refresh();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell title="Create your business account" subtitle="Your AI voice receptionist is ready in a minute.">
      <ErrorBox message={error} />
      <form onSubmit={handleSubmit}>
        <Field id="businessName" label="Business name" required minLength={2} maxLength={120} value={businessName} onChange={(e) => setBusinessName(e.target.value)} />
        <div style={{ marginBottom: '14px' }}>
          <label htmlFor="country" className="form-label" style={{ display: 'block', marginBottom: '6px' }}>Country</label>
          <select id="country" className="form-input" style={{ width: '100%' }} value={country} onChange={(e) => onCountry(e.target.value)}>
            {COUNTRIES.map((c) => (
              <option key={c.code} value={c.code}>{c.name}</option>
            ))}
          </select>
        </div>
        <div style={{ marginBottom: '14px' }}>
          <label htmlFor="timezone" className="form-label" style={{ display: 'block', marginBottom: '6px' }}>Timezone</label>
          <select id="timezone" className="form-input" style={{ width: '100%' }} value={timezone} onChange={(e) => setTimezone(e.target.value)}>
            {TIMEZONES.map((tz) => (
              <option key={tz} value={tz}>{tz}</option>
            ))}
          </select>
        </div>
        <Field id="email" label="Work email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <Field id="password" label="Password (min 8 characters)" type="password" autoComplete="new-password" minLength={8} required value={password} onChange={(e) => setPassword(e.target.value)} />
        <button type="submit" className="btn btn-primary" disabled={loading} style={{ width: '100%', justifyContent: 'center' }}>
          {loading ? 'Creating account...' : 'Create account'}
        </button>
      </form>
      <Divider />
      <GoogleButton href={googleHref} label="Continue with Google" />
      <p className="text-body" style={{ marginTop: '20px', textAlign: 'center' }}>
        Already have an account? <Link href="/auth/login">Sign in</Link>
      </p>
    </AuthShell>
  );
}

export default function SignupPage() {
  return (
    <Suspense fallback={null}>
      <SignupForm />
    </Suspense>
  );
}
