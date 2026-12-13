"use client";

import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { loginApiV1AuthLoginPost } from "@/client/sdk.gen";
import { AuthEnterpriseCTA } from "@/components/auth/AuthEnterpriseCTA";
import { AuthShell } from "@/components/auth/AuthShell";
import { FirebasePhoneLogin } from "@/components/auth/FirebasePhoneLogin";
import { PhoneLogin } from "@/components/auth/PhoneLogin";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  firebaseEmailSignIn,
  firebaseGoogleSignIn,
  isFirebaseConfigured,
} from "@/lib/firebase/client";
import { hqRequest, useHqBackendUrl } from "@/lib/hq/client";

interface FirebaseSessionPayload {
  token: string;
  user: { id: number; email: string | null; name?: string | null; organization_id?: number | null; provider_id?: string | null };
}

export function LoginForm({ signupEnabled }: { signupEnabled: boolean }) {
  const baseUrl = useHqBackendUrl();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [googleBusy, setGoogleBusy] = useState(false);
  const [method, setMethod] = useState<"email" | "sms" | "whatsapp">("email");
  const firebaseReady = isFirebaseConfigured();

  async function persistAndRedirect(token: string, user: FirebaseSessionPayload["user"]) {
    await fetch("/api/auth/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, user }),
    });
    window.location.href = "/after-sign-in";
  }

  async function handleGoogleSignIn() {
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
      toast.error(err instanceof Error ? err.message : "Google sign-in failed.");
      setGoogleBusy(false);
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);

    try {
      if (firebaseReady) {
        try {
          const idToken = await firebaseEmailSignIn(email, password);
          const fbRes = await hqRequest<FirebaseSessionPayload>(baseUrl, "/auth/firebase/session", {
            method: "POST",
            body: { id_token: idToken, portal: "customer" },
            auth: false,
          });
          await persistAndRedirect(fbRes.token, fbRes.user);
          return;
        } catch {
          // Fall back to local password auth for accounts created before Firebase was enabled
        }
      }

      const res = await loginApiV1AuthLoginPost({
        body: { email, password },
      });

      if (res.error || !res.data) {
        const detail = (res.error as { detail?: string })?.detail;
        toast.error(detail || "Login failed");
        return;
      }

      await persistAndRedirect(res.data.token, res.data.user);
    } catch {
      toast.error("An error occurred. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell enterpriseSlot={<AuthEnterpriseCTA />}>
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
        <p className="text-sm text-muted-foreground">
          Choose a sign-in method to continue
        </p>
      </div>

      {firebaseReady && (
        <>
          <Button
            type="button"
            variant="outline"
            className="w-full"
            disabled={googleBusy || loading}
            onClick={handleGoogleSignIn}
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

      <div role="tablist" aria-label="Sign-in method" className="grid grid-cols-3 gap-1 rounded-lg bg-muted p-1 text-sm">
        {(
          [
            { id: "email", label: "Email" },
            { id: "sms", label: "SMS OTP" },
            { id: "whatsapp", label: "WhatsApp" },
          ] as const
        ).map((m) => (
          <button
            key={m.id}
            type="button"
            role="tab"
            aria-selected={method === m.id}
            onClick={() => setMethod(m.id)}
            className={`rounded-md px-2 py-1.5 font-medium transition-colors ${method === m.id ? "bg-background shadow-sm" : "text-muted-foreground"}`}
          >
            {m.label}
          </button>
        ))}
      </div>

      {method === "whatsapp" ? (
        <PhoneLogin />
      ) : method === "sms" ? (
        <FirebasePhoneLogin />
      ) : (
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
              placeholder="Enter your password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>
          <Button type="submit" className="w-full" disabled={loading || googleBusy}>
            {loading ? "Signing in..." : "Sign in"}
          </Button>
          <p className="text-center text-sm">
            <Link href="/auth/reset-password" className="text-muted-foreground underline-offset-4 hover:underline">
              Forgot password?
            </Link>
          </p>
        </form>
      )}

      {signupEnabled && (
        <p className="text-center text-sm text-muted-foreground">
          Don&apos;t have an account?{" "}
          <Link href="/auth/signup" className="text-primary underline-offset-4 hover:underline">
            Sign up
          </Link>
        </p>
      )}
    </AuthShell>
  );
}
