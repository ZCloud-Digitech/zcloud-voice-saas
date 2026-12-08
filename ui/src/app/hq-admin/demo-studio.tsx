"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { HqApiError, hqRequest, hqSession } from "@/lib/hq/client";

type Telemetry = {
  countdown: string; mood: string; phase: string; ended: boolean; grounded_in_knowledge: boolean;
};

const MOOD_STYLE: Record<string, string> = {
  angry: "bg-red-100 text-red-800", urgent: "bg-amber-100 text-amber-800",
  curious: "bg-blue-100 text-blue-800", neutral: "bg-slate-100 text-slate-800",
};

export function DemoStudioPanel({ baseUrl }: { baseUrl: string }) {
  const [persona, setPersona] = useState("Asha");
  const [gender, setGender] = useState<"female" | "male">("female");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [siteUrl, setSiteUrl] = useState("");
  const [chunks, setChunks] = useState(0);
  const [phone, setPhone] = useState("+91");
  const [code, setCode] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [verified, setVerified] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [telemetry, setTelemetry] = useState<Telemetry | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const pcRef = useRef<RTCPeerConnection | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const streamAbort = useRef<AbortController | null>(null);

  const req = useCallback(
    <T,>(path: string, method = "POST", body?: unknown) => hqRequest<T>(baseUrl, path, { method, body }),
    [baseUrl],
  );

  async function run(fn: () => Promise<void>, ok?: string) {
    setBusy(true); setErr(null); setNote(null);
    try { await fn(); if (ok) setNote(ok); }
    catch (e) { setErr(e instanceof HqApiError ? e.message : "Something went wrong"); }
    finally { setBusy(false); }
  }

  const ensureSession = async () => {
    if (sessionId) return sessionId;
    const r = await req<{ session_id: string }>("/hq/demo/sessions", "POST", { persona, gender });
    setSessionId(r.session_id);
    return r.session_id;
  };

  const watchTelemetry = (sid: string) => {
    streamAbort.current?.abort();
    const ctrl = new AbortController();
    streamAbort.current = ctrl;
    void (async () => {
      try {
        const res = await fetch(`${baseUrl}/api/v1/hq/demo/sessions/${sid}/telemetry`, {
          headers: { Authorization: `Bearer ${hqSession.token() ?? ""}` }, signal: ctrl.signal,
        });
        const reader = res.body?.getReader();
        if (!reader) return;
        const decoder = new TextDecoder();
        let buf = "";
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          const parts = buf.split("\n\n");
          buf = parts.pop() ?? "";
          for (const part of parts) {
            const line = part.split("\n").find((l) => l.startsWith("data: "));
            if (line) setTelemetry(JSON.parse(line.slice(6)) as Telemetry);
          }
        }
      } catch { /* stream closed */ }
    })();
  };

  const endSession = useCallback(async () => {
    pcRef.current?.close(); pcRef.current = null;
    streamAbort.current?.abort();
    if (sessionId) { try { await req(`/hq/demo/sessions/${sessionId}`, "DELETE"); } catch { /* already purged */ } }
    setSessionId(null); setChunks(0); setOtpSent(false); setVerified(false); setCode(""); setTelemetry(null);
  }, [req, sessionId]);

  useEffect(() => () => { pcRef.current?.close(); streamAbort.current?.abort(); }, []);

  async function uploadFile(file: File) {
    const sid = await ensureSession();
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${baseUrl}/api/v1/hq/demo/sessions/${sid}/knowledge/file`, {
      method: "POST", headers: { Authorization: `Bearer ${hqSession.token() ?? ""}` }, body: form,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new HqApiError(res.status, typeof data.detail === "string" ? data.detail : "Upload failed");
    setChunks(data.chunks);
  }

  async function startBrowserCall() {
    const sid = await ensureSession();
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const pc = new RTCPeerConnection({ iceServers: [{ urls: "stun:stun.l.google.com:19302" }] });
    pcRef.current = pc;
    stream.getTracks().forEach((t) => pc.addTrack(t, stream));
    pc.ontrack = (ev) => { if (audioRef.current) audioRef.current.srcObject = ev.streams[0]; };
    pc.onconnectionstatechange = () => {
      if (["failed", "closed", "disconnected"].includes(pc.connectionState)) { stream.getTracks().forEach((t) => t.stop()); }
    };
    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    await new Promise<void>((resolve) => {
      if (pc.iceGatheringState === "complete") return resolve();
      pc.addEventListener("icegatheringstatechange", () => pc.iceGatheringState === "complete" && resolve());
      setTimeout(resolve, 2500);
    });
    const answer = await req<{ sdp: string; type: RTCSdpType }>(
      `/hq/demo/sessions/${sid}/webrtc/offer`, "POST", { sdp: pc.localDescription?.sdp, type: pc.localDescription?.type },
    );
    await pc.setRemoteDescription({ sdp: answer.sdp, type: answer.type });
    watchTelemetry(sid);
  }

  const grounded = telemetry?.grounded_in_knowledge ?? chunks > 0;

  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        Everything here lives in Redis for 15 minutes and is erased when the session ends. No transcript,
        phone number or uploaded text is saved to the database.
      </p>

      <section className="grid gap-4 md:grid-cols-3">
        <div><Label>Agent name</Label><Input value={persona} maxLength={40} onChange={(e) => setPersona(e.target.value)} /></div>
        <div>
          <Label>Voice</Label>
          <div className="mt-1 flex gap-2">
            {(["female", "male"] as const).map((g) => (
              <Button key={g} type="button" variant={gender === g ? "default" : "outline"} size="sm" onClick={() => setGender(g)}>
                {g === "female" ? "Female" : "Male"}
              </Button>
            ))}
          </div>
          <p className="mt-1 text-xs text-muted-foreground">Sarvam Bulbul v3 · Tamil / Thanglish / English</p>
        </div>
      </section>

      <section className="space-y-3 rounded-lg border p-4">
        <h3 className="font-medium">1. Knowledge</h3>
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-64 flex-1"><Label>Company website</Label>
            <Input placeholder="https://example.com" value={siteUrl} onChange={(e) => setSiteUrl(e.target.value)} /></div>
          <Button disabled={busy || !siteUrl} onClick={() => run(async () => {
            const sid = await ensureSession();
            const r = await req<{ chunks: number }>(`/hq/demo/sessions/${sid}/knowledge/url`, "POST", { url: siteUrl });
            setChunks(r.chunks);
          }, "Website read (up to 5 pages).")}>Read website</Button>
        </div>
        <div><Label>or upload PDF / CSV / DOCX</Label>
          <Input type="file" accept=".pdf,.csv,.docx" onChange={(e) => { const f = e.target.files?.[0]; if (f) void run(() => uploadFile(f), "File read."); }} /></div>
        <p className="text-sm">{chunks > 0 ? `${chunks} knowledge chunks ready` : "No knowledge loaded yet"}</p>
      </section>

      <section className="space-y-3 rounded-lg border p-4">
        <h3 className="font-medium">2. Test it</h3>
        <div className="flex flex-wrap items-center gap-3">
          <Button disabled={busy || chunks === 0} onClick={() => run(startBrowserCall)}>Start in-browser audio test</Button>
          <Button variant="outline" disabled={!sessionId} onClick={() => run(endSession, "Session ended and purged.")}>End &amp; purge</Button>
          <audio ref={audioRef} autoPlay />
        </div>
        <div className="grid gap-2 md:grid-cols-[1fr_auto]">
          <div><Label>Prospect phone (+91…)</Label><Input value={phone} onChange={(e) => setPhone(e.target.value)} /></div>
          <div className="flex items-end"><Button variant="outline" disabled={busy || chunks === 0} onClick={() => run(async () => {
            const sid = await ensureSession();
            await req(`/hq/demo/sessions/${sid}/otp`, "POST", { phone });
            setOtpSent(true); setVerified(false);
          }, "Code sent on WhatsApp (valid 5 minutes).")}>Send code</Button></div>
        </div>
        {otpSent && !verified && (
          <div className="flex items-end gap-2">
            <div><Label>6-digit code</Label><Input value={code} inputMode="numeric" maxLength={6} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} /></div>
            <Button disabled={busy || code.length !== 6} onClick={() => run(async () => {
              await req(`/hq/demo/sessions/${sessionId}/otp/verify`, "POST", { code });
              setVerified(true); setConfirmOpen(true);
            })}>Verify</Button>
          </div>
        )}
        {verified && <Button onClick={() => setConfirmOpen(true)}>Call now…</Button>}
      </section>

      {(telemetry || sessionId) && (
        <section className="flex flex-wrap items-center gap-4 rounded-lg border p-4">
          <span className={`font-mono text-3xl ${telemetry?.phase === "wrapup" ? "text-red-600" : ""}`}>{telemetry?.countdown ?? "02:00"}</span>
          <Badge className={MOOD_STYLE[telemetry?.mood ?? "neutral"]}>Caller mood: {telemetry?.mood ?? "neutral"}</Badge>
          <Badge variant={grounded ? "default" : "outline"}>{grounded ? "Grounded in Uploaded Knowledge" : "No knowledge loaded"}</Badge>
        </section>
      )}

      {err && <p className="text-sm text-red-600">{err}</p>}
      {note && <p className="text-sm text-green-700">{note}</p>}

      <Dialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Can I call now?</DialogTitle>
            <DialogDescription>
              {phone} is verified. The demo call lasts at most 2 minutes and nothing from it is stored.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmOpen(false)}>Not yet</Button>
            <Button disabled={busy} onClick={() => run(async () => {
              await req(`/hq/demo/sessions/${sessionId}/call/start`, "POST", { confirmed: true });
              setConfirmOpen(false); setVerified(false);
              if (sessionId) watchTelemetry(sessionId);
            }, "Calling now…")}>OK / Start Call</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
