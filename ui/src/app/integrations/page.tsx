"use client";

import { Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { PageLayout, PageSection } from "@/components/layout/PageLayout";
import { Button } from "@/components/ui/button";
import { api, FIELD } from "@/lib/phase5Api";

type Crm = { id: number; provider: string; name: string; endpoint_url: string | null; last_synced_at: string | null; last_error: string | null };

const LABELS: Record<string, string> = { zoho: "Zoho CRM", hubspot: "HubSpot", odoo: "Odoo", custom: "Custom ERP" };

export default function IntegrationsPage() {
    const [items, setItems] = useState<Crm[]>([]);
    const [ready, setReady] = useState(true);
    const [provider, setProvider] = useState("hubspot");
    const [name, setName] = useState("");
    const [endpoint, setEndpoint] = useState("");
    const [apiKey, setApiKey] = useState("");
    const [mapping, setMapping] = useState("email=lead.email\nfirstname=lead.name\nphone=lead.phone");
    const [outcomes, setOutcomes] = useState("");

    const load = useCallback(async () => {
        const r = await api<{ integrations: Crm[]; vault_ready: boolean }>("get", "/crm");
        if (r.data) { setItems(r.data.integrations); setReady(r.data.vault_ready); }
    }, []);
    useEffect(() => { void load(); }, [load]);

    const save = async () => {
        const field_mapping = Object.fromEntries(mapping.split("\n").map((l) => l.split("=").map((p) => p.trim())).filter((p) => p.length === 2 && p[0] && p[1]));
        const r = await api("post", "/crm", {
            provider, name, endpoint_url: endpoint || null, api_key: apiKey, field_mapping,
            sync_on_outcomes: outcomes.split(",").map((s) => s.trim()).filter(Boolean),
        });
        if (r.error) return toast.error(r.error);
        setApiKey(""); setName(""); toast.success("Saved. The key is stored encrypted."); void load();
    };

    return <PageLayout title="Integrations" description="CRM & ERP: sync call outcomes and lead fields after every call.">
        {!ready && <p role="alert" className="rounded-lg border border-destructive/50 p-3 text-sm">The credential vault is not configured on this server. Ask your administrator to set VAULT_ENCRYPTION_KEY.</p>}
        <PageSection title="Connect a CRM / ERP" description="API keys are AES-256 encrypted and never shown again.">
            <div className="grid max-w-xl gap-3">
                <select aria-label="Provider" className={FIELD} value={provider} onChange={(e) => setProvider(e.target.value)}>
                    {Object.entries(LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                <input aria-label="Name" className={FIELD} placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
                <input aria-label="Endpoint URL" className={FIELD} placeholder={provider === "odoo" || provider === "custom" ? "Endpoint URL (required)" : "Endpoint URL (optional)"} value={endpoint} onChange={(e) => setEndpoint(e.target.value)} />
                <input aria-label="API key" type="password" autoComplete="off" className={FIELD} placeholder="API key / token" value={apiKey} onChange={(e) => setApiKey(e.target.value)} />
                <label className="text-sm">Field mapping (crm_field=lead.field per line)
                    <textarea className={`${FIELD} h-24 py-2 font-mono`} value={mapping} onChange={(e) => setMapping(e.target.value)} /></label>
                <input aria-label="Sync outcomes" className={FIELD} placeholder="Only sync these outcomes (comma-separated, blank = all)" value={outcomes} onChange={(e) => setOutcomes(e.target.value)} />
                <Button disabled={!ready || !name.trim() || !apiKey.trim()} onClick={save}>Save integration</Button>
            </div>
        </PageSection>
        <PageSection title="Connected">
            <ul className="divide-y">
                {items.map((c) => <li key={c.id} className="flex items-center justify-between py-2 text-sm">
                    <span><b>{c.name}</b> {LABELS[c.provider]} {c.last_error ? <span className="text-destructive">last sync failed: {c.last_error}</span> : c.last_synced_at && <span className="text-muted-foreground">synced</span>}</span>
                    <Button size="sm" variant="ghost" aria-label={`Delete ${c.name}`} onClick={async () => { await api("delete", `/crm/${c.id}`); void load(); }}><Trash2 className="h-4 w-4" /></Button>
                </li>)}
                {items.length === 0 && <li className="py-2 text-sm text-muted-foreground">Nothing connected yet.</li>}
            </ul>
        </PageSection>
    </PageLayout>;
}
