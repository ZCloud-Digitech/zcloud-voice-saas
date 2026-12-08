"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { hqRequest, useHqBackendUrl } from "@/lib/hq/client";

interface PhoneSession {
  token: string;
  user: { id: number; email: string | null };
}

/** Sign in with a one-time code sent over WhatsApp. Email/password and Google are unchanged. */
export function PhoneLogin() {
  const baseUrl = useHqBackendUrl();
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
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

  if (enabled === false) {
    return (
      <p role="status" className="rounded-md border p-3 text-sm text-muted-foreground">
        WhatsApp sign-in is not configured on this server. Please use your email and password.
      </p>
    );
  }

  async function sendCode(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await hqRequest<{ message: string }>(baseUrl, "/auth/phone/request-otp", {
        method: "POST",
        body: { phone, purpose: "login" },
        auth: false,
      });
      setSent(true);
      toast.success(r.message);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not send the code.");
    } finally {
      setBusy(false);
    }
  }

  async function verify(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await hqRequest<PhoneSession>(baseUrl, "/auth/phone/login", {
        method: "POST",
        body: { phone, code },
        auth: false,
      });
      await fetch("/api/auth/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: res.token, user: res.user }),
      });
      window.location.href = "/after-sign-in";
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Sign-in failed.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={sent ? verify : sendCode} className="space-y-4">
      <div className="space-y-2">
        <Label htmlFor="wa-phone">WhatsApp number (with country code)</Label>
        <Input
          id="wa-phone"
          inputMode="tel"
          autoComplete="tel"
          placeholder="+919876543210"
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          disabled={sent}
          required
        />
      </div>
      {sent && (
        <div className="space-y-2">
          <Label htmlFor="wa-code">6-digit code</Label>
          <Input
            id="wa-code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            required
          />
          <button type="button" className="text-xs text-muted-foreground underline" onClick={() => { setSent(false); setCode(""); }}>
            Use a different number or resend
          </button>
        </div>
      )}
      <Button type="submit" className="w-full" disabled={busy || enabled === null}>
        {sent ? (busy ? "Verifying..." : "Verify and sign in") : busy ? "Sending..." : "Send code on WhatsApp"}
      </Button>
    </form>
  );
}
