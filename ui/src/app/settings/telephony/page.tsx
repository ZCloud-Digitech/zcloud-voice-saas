"use client";

import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { PageLayout, PageSection } from "@/components/layout/PageLayout";
import { Button } from "@/components/ui/button";
import { api, FIELD } from "@/lib/phase5Api";

type Guide = { carrier: string; steps: { title: string; dial: string }[]; note: string };
type Esc = { enabled: boolean; human_number: string; notify_whatsapp_number: string; fcm_token: string;
    triggers: { caller_requests_human: boolean; angry_mood: boolean; keywords: string[] } };
type Alert = { id: number; brief: { caller_name: string; mood: string; issue_summary: string; attempted_resolution: string }; acknowledged_at: string | null };

export default function TelephonySettingsPage() {
    const [carriers, setCarriers] = useState<Record<string, string>>({});
    const [byotProviders, setByotProviders] = useState<string[]>([]);
    const [carrier, setCarrier] = useState("jio");
    const [sim, setSim] = useState("");
    const [virtual, setVirtual] = useState("");
    const [guide, setGuide] = useState<Guide | null>(null);
    const [code, setCode] = useState("");
    const [verified, setVerified] = useState(false);
    const [provider, setProvider] = useState("exotel");
    const [creds, setCreds] = useState("{\n  \"api_key\": \"\",\n  \"api_token\": \"\"\n}");
    const [callerId, setCallerId] = useState("");
    const [esc, setEsc] = useState<Esc | null>(null);
    const [alerts, setAlerts] = useState<Alert[]>([]);

    const load = useCallback(async () => {
        const [s, e, a] = await Promise.all([
            api<{ carriers: Record<string, string>; byot_providers: string[]; sim: { verified?: boolean } }>("get", "/telephony-setup"),
            api<Esc>("get", "/escalation"),
            api<{ escalations: Alert[] }>("get", "/escalations"),
        ]);
        if (s.data) { setCarriers(s.data.carriers); setByotProviders(s.data.byot_providers); setVerified(!!s.data.sim?.verified); }
        if (e.data) setEsc(e.data);
        if (a.data) setAlerts(a.data.escalations);
    }, []);
    useEffect(() => { void load(); }, [load]);

    const startSim = async () => {
        const r = await api<{ guide: Guide }>("post", "/telephony-setup/sim", { carrier, sim_number: sim, virtual_number: virtual });
        if (r.error) return toast.error(r.error);
        setGuide(r.data!.guide);
    };
    const verify = async () => {
        const r = await api("post", "/telephony-setup/sim/verify", { code });
        if (r.error) return toast.error(r.error);
        setVerified(true); toast.success("Caller ID verified");
    };
    const saveByot = async () => {
        let credentials: Record<string, string>;
        try { credentials = JSON.parse(creds); } catch { return toast.error("Credentials must be valid JSON"); }
        const r = await api("post", "/telephony-setup/byot", { provider, credentials, caller_id: callerId || null });
        if (r.error) return toast.error(r.error);
        toast.success("Trunk saved. Credentials are stored encrypted.");
    };
    const saveEsc = async () => {
        const r = await api("put", "/escalation", esc);
        toast[r.error ? "error" : "success"](r.error ?? "Escalation settings saved");
    };

    return <PageLayout title="Telephony" description="Connect your numbers and set up human takeover.">
        <PageSection title="Option 1: Indian SIM call forwarding" description="Forward calls from your Jio, Airtel, Vi or BSNL SIM to your Z Cloud number.">
            <div className="grid max-w-xl gap-3">
                <select aria-label="Carrier" className={FIELD} value={carrier} onChange={(e) => setCarrier(e.target.value)}>
                    {Object.entries(carriers).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
                <input aria-label="Your SIM number" className={FIELD} placeholder="Your SIM number, e.g. +919876543210" value={sim} onChange={(e) => setSim(e.target.value)} />
                <input aria-label="Z Cloud virtual number" className={FIELD} placeholder="Your Z Cloud virtual number" value={virtual} onChange={(e) => setVirtual(e.target.value)} />
                <Button disabled={!sim.trim() || !virtual.trim()} onClick={startSim}>Get forwarding steps</Button>
            </div>
            {guide && <ol className="mt-4 list-decimal space-y-1 pl-5 text-sm">
                {guide.steps.map((s) => <li key={s.title}>{s.title}: dial <code>{s.dial}</code></li>)}
                <p className="mt-2 text-muted-foreground">{guide.note}</p>
                <div className="mt-3 flex gap-2"><input aria-label="Verification code" className={`${FIELD} max-w-40`} placeholder="6-digit code" value={code} onChange={(e) => setCode(e.target.value)} />
                    <Button variant="outline" onClick={verify}>Verify caller ID</Button></div>
            </ol>}
            {verified && <p className="mt-3 text-sm text-green-600">Caller ID verified.</p>}
        </PageSection>

        <PageSection title="Option 2: Own SIP trunk / cloud telephony (BYOT)" description="Plivo, Exotel, Vobiz, Tata Tele or Twilio.">
            <div className="grid max-w-xl gap-3">
                <select aria-label="Trunk provider" className={FIELD} value={provider} onChange={(e) => setProvider(e.target.value)}>
                    {byotProviders.map((p) => <option key={p} value={p}>{p}</option>)}</select>
                <textarea aria-label="Credentials JSON" className={`${FIELD} h-28 py-2 font-mono`} value={creds} onChange={(e) => setCreds(e.target.value)} />
                <input aria-label="Caller ID" className={FIELD} placeholder="Caller ID (optional)" value={callerId} onChange={(e) => setCallerId(e.target.value)} />
                <Button onClick={saveByot}>Save trunk</Button>
            </div>
        </PageSection>

        {esc && <PageSection title="Human takeover" description="Warm-transfer the call and send a Root-Cause Brief.">
            <div className="grid max-w-xl gap-3 text-sm">
                <label className="flex items-center gap-2"><input type="checkbox" checked={esc.enabled} onChange={(e) => setEsc({ ...esc, enabled: e.target.checked })} />Enable escalation</label>
                <input aria-label="Human escalation number" className={FIELD} placeholder="Human number to transfer to" value={esc.human_number} onChange={(e) => setEsc({ ...esc, human_number: e.target.value })} />
                <input aria-label="WhatsApp alert number" className={FIELD} placeholder="WhatsApp number for the brief" value={esc.notify_whatsapp_number} onChange={(e) => setEsc({ ...esc, notify_whatsapp_number: e.target.value })} />
                <label className="flex items-center gap-2"><input type="checkbox" checked={esc.triggers.caller_requests_human} onChange={(e) => setEsc({ ...esc, triggers: { ...esc.triggers, caller_requests_human: e.target.checked } })} />Caller asks for a human</label>
                <label className="flex items-center gap-2"><input type="checkbox" checked={esc.triggers.angry_mood} onChange={(e) => setEsc({ ...esc, triggers: { ...esc.triggers, angry_mood: e.target.checked } })} />Caller is angry or frustrated</label>
                <input aria-label="Custom keywords" className={FIELD} placeholder="Custom keywords (comma-separated)" value={esc.triggers.keywords.join(", ")}
                    onChange={(e) => setEsc({ ...esc, triggers: { ...esc.triggers, keywords: e.target.value.split(",").map((k) => k.trim()).filter(Boolean) } })} />
                <Button onClick={saveEsc}>Save</Button>
            </div>
            <h3 className="mb-2 mt-6 font-medium">Recent escalations</h3>
            <ul className="divide-y text-sm">
                {alerts.map((a) => <li key={a.id} className="py-2"><b>{a.brief.caller_name}</b> ({a.brief.mood}): {a.brief.issue_summary}
                    <div className="text-muted-foreground">Tried: {a.brief.attempted_resolution}</div>
                    {!a.acknowledged_at && <Button size="sm" variant="outline" onClick={async () => { await api("post", `/escalations/${a.id}/ack`); void load(); }}>Acknowledge</Button>}</li>)}
                {alerts.length === 0 && <li className="py-2 text-muted-foreground">None yet.</li>}
            </ul>
        </PageSection>}
    </PageLayout>;
}
