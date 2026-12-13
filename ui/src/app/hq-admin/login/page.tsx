"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { BrandLogo } from "@/components/BrandLogo";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  firebaseEmailSignIn,
  firebaseGoogleSignIn,
  isFirebaseConfigured,
} from "@/lib/firebase/client";
import { type HqProfile, hqRequest, hqSession, useHqBackendUrl } from "@/lib/hq/client";

const ERRORS: Record<string, string> = {
  google_not_configured: "Google sign-in is not configured on this server.",
  google_cancelled: "Google sign-in was cancelled.",
  google_state_invalid: "Google sign-in expired. Please try again.",
  google_failed: "Google sign-in failed. Please try again.",
  google_email_unverified: "Your Google email is not verified.",
  invite_invalid: "This invite is invalid or has expired.",
  not_authorized: "This account is not authorised for HQ access.",
};

function LoginInner() {
  const router = useRouter();
  const params = useSearchParams();
  const baseUrl = useHqBackendUrl();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const invite = params.get("invite");
  const firebaseReady = isFirebaseConfigured();

  // Legacy Google redirect returns with #token=... or #error=...
  useEffect(() => {
    const hash = window.location.hash.replace(/^#/, "");
    if (!hash) return;
    const h = new URLSearchParams(hash);
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    const err = h.get("error");
    if (err) {
      setError(ERRORS[err] ?? "Sign-in failed.");
      return;
    }
    const token = h.get("token");
    if (token) {
      hqSession.save(token, { email: "", role: "", permissions: [] });
      hqRequest<HqProfile>(baseUrl, "/hq/auth/me")
        .then((profile) => {
          hqSession.save(token, profile);
          router.replace("/hq-admin");
        })
        .catch(() => {
          hqSession.clear();
          setError("Sign-in failed.");
        });
    }
  }, [baseUrl, router]);

  async function exchangeFirebaseToken(idToken: string) {
    const res = await hqRequest<HqProfile & { token: string }>(baseUrl, "/auth/firebase/session", {
      method: "POST",
      body: { id_token: idToken, portal: "hq", invite_token: invite },
      auth: false,
    });
    hqSession.save(res.token, { email: res.email, role: res.role, permissions: res.permissions });
    router.replace("/hq-admin");
  }

  async function handleFirebaseGoogle() {
    setBusy(true);
    setError(null);
    try {
      const idToken = await firebaseGoogleSignIn();
      await exchangeFirebaseToken(idToken);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Google sign-in failed.");
      setBusy(false);
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (firebaseReady) {
        try {
          const idToken = await firebaseEmailSignIn(email, password);
          await exchangeFirebaseToken(idToken);
          return;
        } catch {
          // Fall back to local HQ password auth for existing local admin passwords
        }
      }

      const res = await hqRequest<HqProfile & { token: string }>(baseUrl, "/hq/auth/login", {
        method: "POST",
        body: { email, password },
        auth: false,
      });
      hqSession.save(res.token, { email: res.email, role: res.role, permissions: res.permissions });
      router.replace("/hq-admin");
    } catch {
      setError("Invalid email or password.");
    } finally {
      setBusy(false);
    }
  }

  const googleUrl = `${baseUrl}/api/v1/hq/auth/google/start${invite ? `?invite=${encodeURIComponent(invite)}` : ""}`;

  return (
    <div className="mx-auto flex min-h-screen max-w-sm flex-col justify-center gap-6 px-4">
      <BrandLogo className="h-8" />
      <div>
        <h1 className="text-xl font-semibold">HQ Admin</h1>
        <p className="text-sm text-muted-foreground">Z Cloud Voice · 24/7 AI Call Agent</p>
      </div>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <div className="flex flex-col gap-2">
          <Label htmlFor="hq-email">Email</Label>
          <Input id="hq-email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="hq-password">Password</Label>
          <Input id="hq-password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <Button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</Button>
      </form>
      {firebaseReady ? (
        <Button type="button" variant="outline" disabled={busy} onClick={handleFirebaseGoogle}>
          Continue with Google
        </Button>
      ) : (
        <Button variant="outline" asChild>
          <a href={googleUrl}>Continue with Google</a>
        </Button>
      )}
    </div>
  );
}

export default function HqLoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginInner />
    </Suspense>
  );
}
