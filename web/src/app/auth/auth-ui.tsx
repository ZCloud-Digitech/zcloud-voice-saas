'use client';

import React from 'react';

/** Shared, minimal building blocks for the public auth pages. */

export const ERROR_MESSAGES: Record<string, string> = {
  google_not_configured: 'Google sign-in is not available yet. Please use email and password.',
  google_cancelled: 'Google sign-in was cancelled.',
  google_state_invalid: 'Google sign-in expired or was tampered with. Please try again.',
  google_email_unverified: 'Your Google email address is not verified.',
  google_account_not_allowed: 'This account cannot sign in here.',
  google_account_mismatch: 'This email is already linked to a different Google account.',
  email_already_exists: 'An account with this email already exists. Please log in.',
  no_tenant_assigned: 'Your account does not belong to an active organization.',
  google_failed: 'Google sign-in failed. Please try again.',
};

export function AuthShell({ title, subtitle, children }: { title: string; subtitle: string; children: React.ReactNode }) {
  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '24px 16px',
        background: 'var(--bg-primary, #0b0f19)',
      }}
    >
      <div className="card" style={{ width: '100%', maxWidth: '420px', padding: '32px' }}>
        <h1 className="title-xl" style={{ marginBottom: '6px' }}>{title}</h1>
        <p className="text-body" style={{ marginBottom: '24px' }}>{subtitle}</p>
        {children}
      </div>
    </div>
  );
}

export function GoogleButton({ href, label }: { href: string; label: string }) {
  return (
    <a
      href={href}
      className="btn btn-secondary"
      style={{ width: '100%', justifyContent: 'center', display: 'flex', gap: '10px', alignItems: 'center' }}
    >
      <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
        <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.3-.4-3.5z" />
        <path fill="#FF3D00" d="M6.3 14.7l6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
        <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-7.9l-6.5 5C9.5 39.6 16.2 44 24 44z" />
        <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.3-.4-3.5z" />
      </svg>
      {label}
    </a>
  );
}

export function Divider() {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '12px', margin: '20px 0' }}>
      <div style={{ flex: 1, height: 1, background: 'var(--border-color, #2a3142)' }} />
      <span className="text-body" style={{ fontSize: '12px' }}>or</span>
      <div style={{ flex: 1, height: 1, background: 'var(--border-color, #2a3142)' }} />
    </div>
  );
}

export function Field(props: React.InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  const { label, id, ...rest } = props;
  return (
    <div style={{ marginBottom: '14px' }}>
      <label htmlFor={id} className="form-label" style={{ display: 'block', marginBottom: '6px' }}>{label}</label>
      <input id={id} className="form-input" style={{ width: '100%' }} {...rest} />
    </div>
  );
}

export function ErrorBox({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div role="alert" className="text-body" style={{ color: '#f87171', marginBottom: '14px' }}>
      {message}
    </div>
  );
}
