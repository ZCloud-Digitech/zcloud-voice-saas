"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { AuthShell } from "@/components/auth/AuthShell";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { firebaseSendPasswordReset, isFirebaseConfigured } from "@/lib/firebase/client";
import { hqRequest, useHqBackendUrl } from "@/lib/hq/client";

/** Password reset via Firebase Email Reset link or WhatsApp one-time code. */
export default function ResetPasswordPage() {
  const baseUrl = useHqBackendUrl();
  const firebaseReady = isFirebaseConfigured();
  const [method, setMethod] = useState<"email" | "whatsapp">(firebaseReady ? "email" : "whatsapp");
  const [email, setEmail] = useState("");
  const [emailSent, setEmailSent] = useState(false);

  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [sent, setSent] = useState(false);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    hqRequest<{ enabled: boolean }>(baseUrl, "/auth/phone/config", { auth: false })
      .then((r) => alive && setEnabled(r.enabled))
      .catch(() => alive && setEnabled(false));
    return () => {
      alive = false;
    };
  }, [baseUrl]);

  async function submitEmailReset(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await firebaseSendPasswordReset(email.trim());
      setEmailSent(true);
      toast.success("Password reset link sent to your email.");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not send reset email.");
    } finally {
      setBusy(false);
    }
  }

  async function submitWhatsApp(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      if (!sent) {
        const r = await hqRequest<{ message: string }>(baseUrl, "/auth/phone/request-otp", {
          method: "POST",
          body: { phone, purpose: "reset" },
          auth: false,
        });
        setSent(true);
        toast.success(r.message);
      } else {
        const r = await hqRequest<{ message: string }>(baseUrl, "/auth/phone/reset-password", {
          method: "POST",
          body: { phone, code, new_password: password },
          auth: false,
        });
        toast.success(r.message);
        setDone(true);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell>
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">Reset password</h1>
        <p className="text-sm text-muted-foreground">
          {method === "email"
            ? "We will send a password reset link to your email."
            : "We will send a one-time code to your linked WhatsApp number."}
        </p>
      </div>

      {firebaseReady && (
        <div role="tablist" aria-label="Reset method" className="grid grid-cols-2 gap-1 rounded-lg bg-muted p-1 text-sm">
          {(["email", "whatsapp"] as const).map((m) => (
            <button
              key={m}
              type="button"
              role="tab"
              aria-selected={method === m}
              onClick={() => setMethod(m)}
              className={`rounded-md px-3 py-1.5 font-medium transition-colors ${method === m ? "bg-background shadow-sm" : "text-muted-foreground"}`}
            >
              {m === "email" ? "Email" : "WhatsApp"}
            </button>
          ))}
        </div>
      )}

      {method === "email" && firebaseReady ? (
        emailSent ? (
          <p className="rounded-md border p-3 text-center text-sm">
            Check your inbox for the reset link.{" "}
            <Link className="underline" href="/auth/login">Back to sign in</Link>
          </p>
        ) : (
          <form onSubmit={submitEmailReset} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="rp-email">Email</Label>
              <Input
                id="rp-email"
                type="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <Button type="submit" className="w-full" disabled={busy}>
              {busy ? "Sending..." : "Send reset link"}
            </Button>
          </form>
        )
      ) : enabled === false ? (
        <p role="status" className="rounded-md border p-3 text-sm text-muted-foreground">
          WhatsApp is not configured on this server. Please contact support to reset your password.
        </p>
      ) : done ? (
        <p className="text-center text-sm">Password updated. <Link className="underline" href="/auth/login">Sign in</Link></p>
      ) : (
        <form onSubmit={submitWhatsApp} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="rp-phone">WhatsApp number (with country code)</Label>
            <Input id="rp-phone" inputMode="tel" placeholder="+919876543210" value={phone} onChange={(e) => setPhone(e.target.value)} disabled={sent} required />
          </div>
          {sent && (
            <>
              <div className="space-y-2">
                <Label htmlFor="rp-code">6-digit code</Label>
                <Input id="rp-code" inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} required />
              </div>
              <div className="space-y-2">
                <Label htmlFor="rp-pass">New password (min 8 characters)</Label>
                <Input id="rp-pass" type="password" autoComplete="new-password" minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} required />
              </div>
            </>
          )}
          <Button type="submit" className="w-full" disabled={busy || enabled === null}>
            {sent ? "Set new password" : "Send code on WhatsApp"}
          </Button>
        </form>
      )}
      <p className="text-center text-sm text-muted-foreground">
        <Link href="/auth/login" className="text-primary underline-offset-4 hover:underline">Back to sign in</Link>
      </p>
    </AuthShell>
  );
}
