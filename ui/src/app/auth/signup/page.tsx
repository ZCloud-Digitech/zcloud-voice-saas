"use client";

import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { signupApiV1AuthSignupPost } from "@/client/sdk.gen";
import { AuthEnterpriseCTA } from "@/components/auth/AuthEnterpriseCTA";
import { AuthShell } from "@/components/auth/AuthShell";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  firebaseEmailSignUp,
  firebaseGoogleSignIn,
  isFirebaseConfigured,
} from "@/lib/firebase/client";
import { hqRequest, useHqBackendUrl } from "@/lib/hq/client";

interface FirebaseSessionPayload {
  token: string;
  user: { id: number; email: string | null; name?: string | null; organization_id?: number | null; provider_id?: string | null };
}

export default function SignupPage() {
  const baseUrl = useHqBackendUrl();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [googleBusy, setGoogleBusy] = useState(false);
  const firebaseReady = isFirebaseConfigured();

  async function persistAndRedirect(token: string, user: FirebaseSessionPayload["user"]) {
    await fetch("/api/auth/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, user }),
    });
    window.location.href = "/after-sign-in";
  }

  async function handleGoogleSignup() {
    setGoogleBusy(true);
    try {
      const idToken = await firebaseGoogleSignIn();
      const res = await hqRequest<FirebaseSessionPayload>(baseUrl, "/auth/firebase/session", {
        method: "POST",
        body: { id_token: idToken, portal: "customer" },
        auth: false,
      });
      await persistAndRedirect(res.token, res.user);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Google sign-up failed.");
      setGoogleBusy(false);
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (password.length < 8) {
      toast.error("Password must be at least 8 characters");
      return;
    }

    if (password !== confirmPassword) {
      toast.error("Passwords do not match");
      return;
    }

    setLoading(true);

    try {
      if (firebaseReady) {
        const idToken = await firebaseEmailSignUp(email, password);
        const fbRes = await hqRequest<FirebaseSessionPayload>(baseUrl, "/auth/firebase/session", {
          method: "POST",
          body: { id_token: idToken, portal: "customer" },
          auth: false,
        });
        await persistAndRedirect(fbRes.token, fbRes.user);
        return;
      }

      const res = await signupApiV1AuthSignupPost({
        body: { email, password },
      });

      if (res.error || !res.data) {
        const detail = (res.error as { detail?: string })?.detail;
        toast.error(detail || "Signup failed");
        return;
      }

      await persistAndRedirect(res.data.token, res.data.user);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "An error occurred. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell enterpriseSlot={<AuthEnterpriseCTA />}>
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">Create an account</h1>
        <p className="text-sm text-muted-foreground">Enter your details to get started</p>
      </div>

      {firebaseReady && (
        <>
          <Button
            type="button"
            variant="outline"
            className="w-full"
            disabled={googleBusy || loading}
            onClick={handleGoogleSignup}
          >
            {googleBusy ? "Connecting to Google..." : "Continue with Google"}
          </Button>
          <div className="relative flex items-center text-xs uppercase text-muted-foreground">
            <span className="flex-1 border-t" />
            <span className="px-2">or</span>
            <span className="flex-1 border-t" />
          </div>
        </>
      )}

      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="email">Email</Label>
          <Input
            id="email"
            type="email"
            placeholder="you@example.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="password">Password</Label>
          <Input
            id="password"
            type="password"
            placeholder="At least 8 characters"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="confirmPassword">Confirm password</Label>
          <Input
            id="confirmPassword"
            type="password"
            placeholder="Confirm your password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            required
            minLength={8}
          />
        </div>
        <Button type="submit" className="w-full" disabled={loading || googleBusy}>
          {loading ? "Creating account..." : "Create account"}
        </Button>
      </form>

      <p className="text-center text-sm text-muted-foreground">
        Already have an account?{" "}
        <Link href="/auth/login" className="text-primary underline-offset-4 hover:underline">
          Sign in
        </Link>
      </p>
    </AuthShell>
  );
}
