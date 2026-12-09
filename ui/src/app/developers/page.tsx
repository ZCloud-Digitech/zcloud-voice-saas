"use client";

import { Copy, KeyRound, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { PageLayout, PageSection } from "@/components/layout/PageLayout";
import { Button } from "@/components/ui/button";
import { api, FIELD } from "@/lib/phase5Api";

type Key = { id: number; name: string; key_prefix: string; scopes: string[]; last_used_at: string | null };
type Hook = { id: number; url: string; events: string[] };

const copy = (text: string) => navigator.clipboard.writeText(text).then(() => toast.success("Copied"));

export default function DevelopersPage() {
    const [keys, setKeys] = useState<Key[]>([]);
    const [scopes, setScopes] = useState<string[]>([]);
    const [hooks, setHooks] = useState<Hook[]>([]);
    const [events, setEvents] = useState<string[]>([]);
    const [snippet, setSnippet] = useState("");
    const [name, setName] = useState("");
    const [picked, setPicked] = useState<string[]>(["calls:read"]);
    const [url, setUrl] = useState("");
    const [pickedEvents, setPickedEvents] = useState<string[]>(["call.completed"]);
    const [secret, setSecret] = useState<string | null>(null);

    const load = useCallback(async () => {
        const [k, h, m] = await Promise.all([
            api<{ keys: Key[]; available_scopes: string[] }>("get", "/developer/keys"),
            api<{ webhooks: Hook[]; available_events: string[] }>("get", "/developer/webhooks"),
            api<{ config: unknown }>("get", "/developer/mcp-snippet"),
        ]);
        if (k.data) { setKeys(k.data.keys); setScopes(k.data.available_scopes); }
        if (h.data) { setHooks(h.data.webhooks); setEvents(h.data.available_events); }
        if (m.data) setSnippet(JSON.stringify(m.data.config, null, 2));
    }, []);
    useEffect(() => { void load(); }, [load]);

    const toggle = (list: string[], set: (v: string[]) => void, v: string) =>
        set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

    const createKey = async () => {
        const r = await api<{ api_key: string }>("post", "/developer/keys", { name, scopes: picked });
        if (r.error) return toast.error(r.error);
        setSecret(r.data!.api_key); setName(""); void load();
    };
    const createHook = async () => {
        const r = await api<{ secret: string }>("post", "/developer/webhooks", { url, events: pickedEvents });
        if (r.error) return toast.error(r.error);
        setSecret(r.data!.secret); setUrl(""); void load();
    };

    return <PageLayout title="Developers" description="API keys, webhooks and the Z Cloud MCP server for your own software.">
        {secret && <div role="status" className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-4 text-sm">
            <p className="mb-2 font-medium">Copy this now. It will not be shown again.</p>
            <code className="break-all">{secret}</code>
            <Button size="sm" variant="outline" className="ml-3" onClick={() => copy(secret)}><Copy className="mr-1 h-3 w-3" />Copy</Button>
            <Button size="sm" variant="ghost" onClick={() => setSecret(null)}>Done</Button>
        </div>}

        <PageSection title="API keys" description="Send as Authorization: Bearer zc_live_… to /api/v1/public/…">
            <div className="mb-4 flex flex-wrap items-end gap-3">
                <input aria-label="Key name" className={`${FIELD} max-w-56`} placeholder="Key name" value={name} onChange={(e) => setName(e.target.value)} />
                {scopes.map((s) => <label key={s} className="flex items-center gap-1 text-sm">
                    <input type="checkbox" checked={picked.includes(s)} onChange={() => toggle(picked, setPicked, s)} />{s}</label>)}
                <Button disabled={!name.trim() || picked.length === 0} onClick={createKey}><KeyRound className="mr-1 h-4 w-4" />Create key</Button>
            </div>
            <ul className="divide-y">
                {keys.map((k) => <li key={k.id} className="flex items-center justify-between py-2 text-sm">
                    <span><b>{k.name}</b> <code>{k.key_prefix}…</code> <span className="text-muted-foreground">{k.scopes.join(", ")}</span></span>
                    <Button size="sm" variant="ghost" aria-label={`Revoke ${k.name}`} onClick={async () => { await api("delete", `/developer/keys/${k.id}`); void load(); }}><Trash2 className="h-4 w-4" /></Button>
                </li>)}
                {keys.length === 0 && <li className="py-2 text-sm text-muted-foreground">No keys yet.</li>}
            </ul>
        </PageSection>

        <PageSection title="Outbound webhooks" description="Signed with HMAC-SHA256 in X-ZCloud-Signature.">
            <div className="mb-4 flex flex-wrap items-end gap-3">
                <input aria-label="Webhook URL" className={`${FIELD} max-w-80`} placeholder="https://example.com/hook" value={url} onChange={(e) => setUrl(e.target.value)} />
                {events.map((ev) => <label key={ev} className="flex items-center gap-1 text-sm">
                    <input type="checkbox" checked={pickedEvents.includes(ev)} onChange={() => toggle(pickedEvents, setPickedEvents, ev)} />{ev}</label>)}
                <Button disabled={!url.trim() || pickedEvents.length === 0} onClick={createHook}>Add webhook</Button>
            </div>
            <ul className="divide-y">
                {hooks.map((h) => <li key={h.id} className="flex items-center justify-between py-2 text-sm">
                    <span>{h.url} <span className="text-muted-foreground">{h.events.join(", ")}</span></span>
                    <Button size="sm" variant="ghost" aria-label={`Delete ${h.url}`} onClick={async () => { await api("delete", `/developer/webhooks/${h.id}`); void load(); }}><Trash2 className="h-4 w-4" /></Button>
                </li>)}
            </ul>
        </PageSection>

        <PageSection title="Z Cloud MCP Server" description="Needs a key with the agents:read scope.">
            <pre className="overflow-x-auto rounded-md bg-muted p-3 text-xs">{snippet}</pre>
            <Button size="sm" variant="outline" className="mt-2" onClick={() => copy(snippet)}><Copy className="mr-1 h-3 w-3" />Copy snippet</Button>
        </PageSection>
    </PageLayout>;
}
