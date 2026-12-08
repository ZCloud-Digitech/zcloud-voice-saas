"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { BrandLogo } from "@/components/BrandLogo";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { hqRequest, hqSession, useHqBackendUrl } from "@/lib/hq/client";

interface InviteInfo {
  kind: "PARTNER_ADMIN" | "CLIENT_OWNER";
  email: string;
  role?: string | null;
}

export default function AcceptInvitePage() {
  const { token } = useParams<{ token: string }>();
  const router = useRouter();
  const baseUrl = useHqBackendUrl();
  const [info, setInfo] = useState<InviteInfo | null>(null);
  const [invalid, setInvalid] = useState(false);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    hqRequest<InviteInfo>(baseUrl, `/hq/invites/${encodeURIComponent(token)}`, { auth: false })
      .then(setInfo)
      .catch(() => setInvalid(true));
  }, [baseUrl, token]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await hqRequest<{ kind: string; token: string; email: string; role?: string; permissions?: string[] }>(
        baseUrl,
        `/hq/invites/${encodeURIComponent(token)}/accept`,
        { method: "POST", body: { password, name: name || null }, auth: false },
      );
      if (res.kind === "PARTNER_ADMIN") {
        hqSession.save(res.token, { email: res.email, role: res.role ?? "", permissions: res.permissions ?? [] });
        router.replace("/hq-admin");
      } else {
        router.replace("/auth/login");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not activate the invite.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-screen max-w-sm flex-col justify-center gap-6 px-4">
      <BrandLogo className="h-8" />
      {invalid ? (
        <p role="alert">This invite link is invalid, expired or already used. Ask your administrator for a new one.</p>
      ) : !info ? (
        <p className="text-sm text-muted-foreground">Checking invite…</p>
      ) : (
        <>
          <div>
            <h1 className="text-xl font-semibold">Activate your access</h1>
            <p className="text-sm text-muted-foreground">
              {info.email}
              {info.role ? ` · ${info.role.replace(/_/g, " ").toLowerCase()}` : ""}
            </p>
          </div>
          <form onSubmit={submit} className="flex flex-col gap-4">
            <div className="flex flex-col gap-2">
              <Label htmlFor="inv-name">Your name (optional)</Label>
              <Input id="inv-name" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="inv-pass">Choose a password (min 10 characters)</Label>
              <Input id="inv-pass" type="password" minLength={10} required autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
            {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
            <Button type="submit" disabled={busy}>{busy ? "Activating…" : "Activate"}</Button>
          </form>
          {info.kind === "PARTNER_ADMIN" && (
            <Button variant="outline" asChild>
              <a href={`/hq-admin/login?invite=${encodeURIComponent(token)}`}>Use Google instead</a>
            </Button>
          )}
        </>
      )}
    </div>
  );
}
