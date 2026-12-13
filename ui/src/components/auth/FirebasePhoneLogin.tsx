"use client";

import { type ConfirmationResult } from "firebase/auth";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { firebaseSendPhoneOtp, isFirebaseConfigured } from "@/lib/firebase/client";
import { hqRequest, useHqBackendUrl } from "@/lib/hq/client";

interface FirebaseCustomerSession {
  token: string;
  user: { id: number; email: string | null };
}

export function FirebasePhoneLogin() {
  const baseUrl = useHqBackendUrl();
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [confirmation, setConfirmation] = useState<ConfirmationResult | null>(null);
  const [busy, setBusy] = useState(false);

  if (!isFirebaseConfigured()) {
    return (
      <p role="status" className="rounded-md border p-3 text-sm text-muted-foreground">
        Phone SMS OTP is not configured yet. Please sign in with your email and password.
      </p>
    );
  }

  async function sendOtp(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const result = await firebaseSendPhoneOtp(phone, "firebase-recaptcha-container");
      setConfirmation(result);
      toast.success("Verification code sent via SMS.");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not send SMS code.");
    } finally {
      setBusy(false);
    }
  }

  async function verifyOtp(e: React.FormEvent) {
    e.preventDefault();
    if (!confirmation) return;
    setBusy(true);
    try {
      const cred = await confirmation.confirm(code.trim());
      const idToken = await cred.user.getIdToken();
      const res = await hqRequest<FirebaseCustomerSession>(baseUrl, "/auth/firebase/session", {
        method: "POST",
        body: { id_token: idToken, portal: "customer" },
        auth: false,
      });
      await fetch("/api/auth/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: res.token, user: res.user }),
      });
      window.location.href = "/after-sign-in";
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Invalid or expired SMS code.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={confirmation ? verifyOtp : sendOtp} className="space-y-4">
      <div id="firebase-recaptcha-container" />
      <div className="space-y-2">
        <Label htmlFor="sms-phone">Mobile number (with country code)</Label>
        <Input
          id="sms-phone"
          inputMode="tel"
          autoComplete="tel"
          placeholder="+919876543210"
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          disabled={Boolean(confirmation)}
          required
        />
      </div>
      {confirmation && (
        <div className="space-y-2">
          <Label htmlFor="sms-code">6-digit SMS code</Label>
          <Input
            id="sms-code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            placeholder="123456"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            required
          />
        </div>
      )}
      <Button type="submit" className="w-full" disabled={busy}>
        {busy ? "Please wait..." : confirmation ? "Verify & Sign in" : "Send SMS code"}
      </Button>
      {confirmation && (
        <Button
          type="button"
          variant="ghost"
          className="w-full"
          disabled={busy}
          onClick={() => {
            setConfirmation(null);
            setCode("");
          }}
        >
          Use a different number
        </Button>
      )}
    </form>
  );
}
