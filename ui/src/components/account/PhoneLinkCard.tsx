"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

type Call = <T>(path: string, body?: unknown) => Promise<T>;

/** Lets a signed-in user attach a WhatsApp number (verified by a one-time code) for phone sign-in. */
export function PhoneLinkCard({ call }: { call: Call }) {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    call<{ enabled: boolean }>("/auth/phone/config")
      .then((r) => alive && setEnabled(r.enabled))
      .catch(() => alive && setEnabled(false));
    return () => {
      alive = false;
    };
  }, [call]);

  if (enabled === null) return null;

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>WhatsApp sign-in</CardTitle>
        <CardDescription>
          {enabled
            ? "Link your WhatsApp number to sign in or reset your password with a one-time code."
            : "WhatsApp sign-in is not configured on this server."}
        </CardDescription>
      </CardHeader>
      {enabled && (
        <CardContent className="space-y-3">
          <div className="space-y-2">
            <Label htmlFor="link-phone">WhatsApp number (with country code)</Label>
            <Input id="link-phone" inputMode="tel" placeholder="+919876543210" value={phone} onChange={(e) => setPhone(e.target.value)} />
          </div>
          {sent && (
            <div className="space-y-2">
              <Label htmlFor="link-code">6-digit code</Label>
              <Input id="link-code" inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} />
            </div>
          )}
          {!sent ? (
            <Button
              disabled={busy || phone.trim().length < 8}
              onClick={() => run(async () => {
                const r = await call<{ message: string }>("/auth/phone/link/request-otp", { phone, purpose: "login" });
                setSent(true);
                toast.success(r.message);
              })}
            >
              Send code
            </Button>
          ) : (
            <Button
              disabled={busy || code.trim().length < 4}
              onClick={() => run(async () => {
                const r = await call<{ message: string }>("/auth/phone/link/verify", { phone, code });
                toast.success(r.message);
                setSent(false);
                setCode("");
              })}
            >
              Verify and link
            </Button>
          )}
        </CardContent>
      )}
    </Card>
  );
}
