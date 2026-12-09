"use client";

import { CheckCircle2, KeyRound, LoaderCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { client } from "@/client/client.gen";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export const ZC_KEY_PATTERN = /^zc_live_[A-Za-z0-9_-]{16,}$/;

export const LANGUAGES = ["Tamil", "Thanglish", "English", "Hindi", "Telugu", "Malayalam", "Kannada"] as const;
const TONES = ["Friendly", "Professional", "Calm", "Energetic"] as const;

type Status = { has_key: boolean; key_prefix: string | null };

const FIELD = "h-9 w-full rounded-md border bg-background px-2 text-sm";

/** Model tab: activate Z Cloud managed voice with the zc_live_ key e-mailed after billing. */
export function ZCloudActivationCard() {

    const [activeKey, setActiveKey] = useState<string | null>(null);
    const [apiKey, setApiKey] = useState("");
    const [gender, setGender] = useState("female");
    const [language, setLanguage] = useState<string>("English");
    const [speed, setSpeed] = useState(1);
    const [tone, setTone] = useState<string>("Friendly");
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const load = useCallback(async () => {
        try {
            const res = await client.get({ url: "/api/v1/zcloud-key/status" });
            if (res.data) {
                const s = res.data as Status;

                if (s.has_key) setActiveKey(s.key_prefix);
            }
        } catch { /* the card still works without the status */ }
    }, []);
    useEffect(() => { void load(); }, [load]);

    const valid = ZC_KEY_PATTERN.test(apiKey.trim());

    const activate = async () => {
        setBusy(true);
        setError(null);
        try {
            const res = await client.post({
                url: "/api/v1/zcloud-key/activate",
                body: { api_key: apiKey.trim(), voice_gender: gender, language, speed, tone },
                headers: { "Content-Type": "application/json" },
            });
            if (res.error) {
                const reason = (res.error as { detail?: { reason?: string } })?.detail?.reason;
                setError(reason === "subscription_inactive" || reason === "subscription_expired"
                    ? "Your subscription is not active. Renew it on the Billing page."
                    : "That key was not recognised for this organization.");
            } else {
                setActiveKey((res.data as { key_prefix: string }).key_prefix);
                setApiKey("");
            }
        } catch {
            setError("Could not reach Z Cloud. Try again.");
        } finally {
            setBusy(false);
        }
    };

    return <section aria-label="Z Cloud activation" className="mb-6 rounded-xl border bg-card p-5">
        <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-base font-semibold"><KeyRound className="h-4 w-4" aria-hidden />Z Cloud API key</h3>
            {activeKey && <span role="status" className="flex items-center gap-1 rounded-full bg-emerald-500/10 px-2.5 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-300">
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden />Active · {activeKey}…
            </span>}
        </div>
        <p className="mb-4 text-sm text-muted-foreground">
            Paste the <code>zc_live_…</code> key e-mailed to you after billing. Z Cloud then runs your agent&apos;s speech and language models for you, so no vendor keys are needed.
        </p>
        <div className="flex gap-2">
            <Input aria-label="Z Cloud API key" placeholder="zc_live_…" autoComplete="off" value={apiKey} onChange={e => setApiKey(e.target.value)} />
            <Button onClick={activate} disabled={!valid || busy}>{busy && <LoaderCircle className="mr-1 h-4 w-4 animate-spin" aria-hidden />}{activeKey ? "Update key" : "Activate"}</Button>
        </div>
        {apiKey && !valid && <p className="mt-1 text-xs text-muted-foreground">Keys start with zc_live_.</p>}
        {error && <p role="alert" className="mt-2 text-sm text-destructive">{error}</p>}

        <div className="mt-5 grid gap-4 sm:grid-cols-2">
            <label className="text-sm">Voice
                <select aria-label="Voice gender" className={FIELD} value={gender} onChange={e => setGender(e.target.value)}>
                    <option value="female">Female</option><option value="male">Male</option>
                </select>
            </label>
            <label className="text-sm">Language
                <select aria-label="Language" className={FIELD} value={language} onChange={e => setLanguage(e.target.value)}>
                    {LANGUAGES.map(l => <option key={l}>{l}</option>)}
                </select>
            </label>
            <label className="text-sm">Speech speed ({speed.toFixed(1)}x)
                <input aria-label="Speech speed" type="range" min={0.5} max={2} step={0.1} value={speed} onChange={e => setSpeed(Number(e.target.value))} className="w-full" />
            </label>
            <label className="text-sm">Tone
                <select aria-label="Tone" className={FIELD} value={tone} onChange={e => setTone(e.target.value)}>
                    {TONES.map(t => <option key={t}>{t}</option>)}
                </select>
            </label>
        </div>
    </section>;
}
