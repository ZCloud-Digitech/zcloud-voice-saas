"use client";

import { useCallback, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { hqRequest } from "@/lib/hq/client";

type Row = Record<string, unknown>;
type Props = { baseUrl: string };
type Plan = {
  id: number;
  name: string;
  description: string | null;
  amount_minor: number;
  currency: string;
  validity_days: number;
  monthly_minutes_quota: number | null;
  is_active: boolean;
  sort_order: number;
};

const money = (minor: number, currency: string) => `${currency} ${(minor / 100).toFixed(2)}`;

const fmt = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : String(v));
const fmtDate = (v: unknown) => (v ? new Date(String(v)).toLocaleString() : "—");
const selectCls = "h-9 rounded-md border bg-background px-2 text-sm";

function useList<T = Row>(baseUrl: string, path: string) {
  const [rows, setRows] = useState<T[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setRows(await hqRequest<T[]>(baseUrl, path));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [baseUrl, path]);
  useEffect(() => {
    void reload();
  }, [reload]);
  return { rows, error, loading, reload };
}

function State({ error, loading, empty }: { error: string | null; loading: boolean; empty: boolean }) {
  if (error) return <p role="alert" className="py-3 text-sm text-destructive">{error}</p>;
  if (loading) return <p className="py-3 text-sm text-muted-foreground">Loading…</p>;
  if (empty) return <p className="py-3 text-sm text-muted-foreground">Nothing here yet.</p>;
  return null;
}

function useAction(reload: () => Promise<void>) {
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  async function run(fn: () => Promise<unknown>, success?: string) {
    setErr(null);
    setNote(null);
    try {
      await fn();
      if (success) setNote(success);
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Action failed");
    }
  }
  return { err, note, run };
}

function Feedback({ err, note }: { err: string | null; note: string | null }) {
  return (
    <>
      {err && <p role="alert" className="py-2 text-sm text-destructive">{err}</p>}
      {note && <p className="py-2 text-sm text-green-600 break-all">{note}</p>}
    </>
  );
}

// ---------------------------------------------------------------- summary
export function SummaryCards({ baseUrl }: Props) {
  const [data, setData] = useState<Record<string, number> | null>(null);
  useEffect(() => {
    hqRequest<Record<string, number>>(baseUrl, "/hq/summary").then(setData).catch(() => setData(null));
  }, [baseUrl]);
  if (!data) return null;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
      {Object.entries(data).map(([k, v]) => (
        <div key={k} className="rounded-lg border p-3">
          <div className="text-xs text-muted-foreground">{k.replace(/_/g, " ")}</div>
          <div className="text-xl font-semibold">{v}</div>
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- zcloud key
type KeyStatus = { has_key: boolean; key_prefix: string | null; last_used_at: string | null; email_sent?: boolean };

function ZCloudKeyCell({ baseUrl, orgId, version, onStatus }: {
  baseUrl: string; orgId: number; version: number; onStatus?: (s: KeyStatus) => void;
}) {
  const [st, setSt] = useState<KeyStatus | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    hqRequest<KeyStatus>(baseUrl, `/hq/organizations/${orgId}/zcloud-key`)
      .then((r) => { setSt(r); setFailed(false); onStatus?.(r); })
      .catch(() => setFailed(true));
  }, [baseUrl, orgId, version]); // eslint-disable-line react-hooks/exhaustive-deps
  if (failed) return <span className="text-xs text-destructive">Key status unavailable</span>;
  if (!st) return <span className="text-xs text-muted-foreground">…</span>;
  return (
    <div className="text-xs">
      {st.has_key ? <span className="font-mono">{st.key_prefix}…</span> : <span className="text-muted-foreground">No key</span>}
      <div className="text-muted-foreground">{st.has_key ? `Active${st.last_used_at ? ` · used ${fmtDate(st.last_used_at)}` : " · never used"}` : "Not issued"}</div>
    </div>
  );
}

// ---------------------------------------------------------------- clients
export function ClientsPanel({ baseUrl, can }: Props & { can: (p: string) => boolean }) {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (status) params.set("status", status);
  const { rows, error, loading, reload } = useList(baseUrl, `/hq/organizations?${params}`);
  const { err, note: baseNote, run } = useAction(reload);
  const [noteExtra, setNoteExtra] = useState<string | null>(null);
  const note = noteExtra ?? baseNote;
  const plans = useList<Plan>(baseUrl, "/hq/plans");
  const [form, setForm] = useState({ business_name: "", owner_email: "", plan_name: "", monthly_minutes_quota: "" });
  const [planFor, setPlanFor] = useState<number | null>(null);
  const [keyVersion, setKeyVersion] = useState(0);
  const [plan, setPlan] = useState({ plan_name: "", monthly_minutes_quota: "", plan_expires_at: "" });

  return (
    <div className="space-y-4 pt-4">
      <div className="flex flex-wrap items-end gap-2">
        <Input className="max-w-xs" placeholder="Search name or email" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className={selectCls} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status filter">
          <option value="">All statuses</option>
          <option value="ACTIVE">Active</option>
          <option value="PENDING">Pending payment</option>
          <option value="SUSPENDED">Suspended</option>
        </select>
      </div>
      <Feedback err={err} note={note} />
      <State error={error} loading={loading} empty={rows.length === 0} />
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Client</TableHead><TableHead>Status</TableHead><TableHead>Plan</TableHead><TableHead>Billing plan</TableHead>
                <TableHead>Minutes (month / quota)</TableHead><TableHead>Runs 30d</TableHead>
                <TableHead>Plan expires</TableHead><TableHead>Z Cloud key</TableHead><TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((o) => {
                const id = Number(o.id);
                const suspended = o.account_status === "SUSPENDED";
                const needsActivation = o.account_status !== "ACTIVE";
                return (
                  <TableRow key={id}>
                    <TableCell>{fmt(o.owner_email ?? o.provider_id)}<div className="text-xs text-muted-foreground">#{id}</div></TableCell>
                    <TableCell>{fmt(o.account_status)}{suspended && o.suspended_reason ? <div className="text-xs text-muted-foreground">{String(o.suspended_reason)}</div> : null}</TableCell>
                    <TableCell>{fmt(o.plan_name)}</TableCell>
                    <TableCell>
                      {can("billing:write") ? (
                        <select
                          className={selectCls}
                          aria-label={`Billing plan for client ${id}`}
                          value={o.assigned_plan_id ? String(o.assigned_plan_id) : ""}
                          onChange={(e) => void run(() => hqRequest(baseUrl, `/hq/organizations/${id}/billing-plan`, { method: "PUT", body: { plan_id: e.target.value ? Number(e.target.value) : null } }), "Billing plan saved.")}
                        >
                          <option value="">Client chooses</option>
                          {plans.rows.filter((p) => p.is_active || Number(p.id) === Number(o.assigned_plan_id)).map((p) => (
                            <option key={p.id} value={String(p.id)}>{p.name}</option>
                          ))}
                        </select>
                      ) : fmt(plans.rows.find((p) => Number(p.id) === Number(o.assigned_plan_id))?.name)}
                    </TableCell>
                    <TableCell>{fmt(o.minutes_month)} / {fmt(o.monthly_minutes_quota)}</TableCell>
                    <TableCell>{fmt(o.runs_30d)}</TableCell>
                    <TableCell>{fmtDate(o.plan_expires_at)}</TableCell>
                    <TableCell><ZCloudKeyCell baseUrl={baseUrl} orgId={id} version={keyVersion} /></TableCell>
                    <TableCell className="space-x-2 whitespace-nowrap">
                      {can("clients:write") && (needsActivation ? (
                        <Button size="sm" variant="outline" onClick={() => run(() => hqRequest(baseUrl, `/hq/organizations/${id}/activate`, { method: "POST" }), "Activated.")}>{suspended ? "Activate" : "Activate (mark paid)"}</Button>
                      ) : (
                        <Button size="sm" variant="outline" onClick={() => {
                          const reason = window.prompt("Reason for suspension (required)");
                          if (reason && reason.trim().length >= 3) void run(() => hqRequest(baseUrl, `/hq/organizations/${id}/suspend`, { method: "POST", body: { reason: reason.trim() } }), "Suspended.");
                        }}>Suspend</Button>
                      ))}
                      {can("clients:write") && (
                        <Button size="sm" variant="outline" onClick={() => {
                          if (!window.confirm(`Regenerate the zc_live_ key for client #${id}? The old key stops working immediately and the new one is emailed to the owner.`)) return;
                          void run(async () => {
                            const r = await hqRequest<KeyStatus>(baseUrl, `/hq/organizations/${id}/zcloud-key/regenerate`, { method: "POST" });
                            setKeyVersion((v) => v + 1);
                            setNoteExtra(r.email_sent ? `New key ${r.key_prefix}… emailed to the owner.` : `New key ${r.key_prefix}… issued, but the email was NOT sent.`);
                            return r;
                          });
                        }}>Regenerate &amp; Email Key</Button>
                      )}
                      {can("billing:write") && (
                        <Button size="sm" variant="outline" onClick={() => { setPlanFor(planFor === id ? null : id); setPlan({ plan_name: String(o.plan_name ?? ""), monthly_minutes_quota: o.monthly_minutes_quota ? String(o.monthly_minutes_quota) : "", plan_expires_at: "" }); }}>Plan</Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}

      {planFor !== null && (
        <form
          className="grid gap-3 rounded-lg border p-4 md:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => hqRequest(baseUrl, `/hq/organizations/${planFor}/plan`, {
              method: "PUT",
              body: {
                plan_name: plan.plan_name,
                monthly_minutes_quota: plan.monthly_minutes_quota ? Number(plan.monthly_minutes_quota) : null,
                plan_expires_at: plan.plan_expires_at ? new Date(plan.plan_expires_at).toISOString() : null,
              },
            }), "Plan saved.").then(() => setPlanFor(null));
          }}
        >
          <div className="space-y-1"><Label htmlFor="pl-name">Plan name</Label><Input id="pl-name" required value={plan.plan_name} onChange={(e) => setPlan({ ...plan, plan_name: e.target.value })} /></div>
          <div className="space-y-1"><Label htmlFor="pl-q">Monthly minutes</Label><Input id="pl-q" type="number" min={0} value={plan.monthly_minutes_quota} onChange={(e) => setPlan({ ...plan, monthly_minutes_quota: e.target.value })} /></div>
          <div className="space-y-1"><Label htmlFor="pl-e">Expires</Label><Input id="pl-e" type="date" value={plan.plan_expires_at} onChange={(e) => setPlan({ ...plan, plan_expires_at: e.target.value })} /></div>
          <div className="flex items-end"><Button type="submit">Save plan for #{planFor}</Button></div>
        </form>
      )}

      {can("clients:write") && (
        <form
          className="grid gap-3 rounded-lg border p-4 md:grid-cols-5"
          onSubmit={(e) => {
            e.preventDefault();
            void run(async () => {
              const res = await hqRequest<Row>(baseUrl, "/hq/organizations", {
                method: "POST",
                body: {
                  business_name: form.business_name,
                  owner_email: form.owner_email,
                  plan_name: form.plan_name || null,
                  monthly_minutes_quota: form.monthly_minutes_quota ? Number(form.monthly_minutes_quota) : null,
                },
              });
              setForm({ business_name: "", owner_email: "", plan_name: "", monthly_minutes_quota: "" });
              // Never claim an email went out unless the server confirms it did.
              if (res.activation_url) {
                window.alert(`Email is not configured. Share this owner activation link manually (shown once):

${String(res.activation_url)}`);
              }
              return res;
            }, "Client onboarded.");
          }}
        >
          <div className="space-y-1"><Label htmlFor="on-name">Business name</Label><Input id="on-name" required minLength={2} value={form.business_name} onChange={(e) => setForm({ ...form, business_name: e.target.value })} /></div>
          <div className="space-y-1"><Label htmlFor="on-email">Owner email</Label><Input id="on-email" type="email" required value={form.owner_email} onChange={(e) => setForm({ ...form, owner_email: e.target.value })} /></div>
          <div className="space-y-1"><Label htmlFor="on-plan">Plan</Label><Input id="on-plan" value={form.plan_name} onChange={(e) => setForm({ ...form, plan_name: e.target.value })} /></div>
          <div className="space-y-1"><Label htmlFor="on-q">Monthly minutes</Label><Input id="on-q" type="number" min={0} value={form.monthly_minutes_quota} onChange={(e) => setForm({ ...form, monthly_minutes_quota: e.target.value })} /></div>
          <div className="flex items-end"><Button type="submit">Onboard client</Button></div>
        </form>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- calls
export function CallsPanel({ baseUrl }: Props) {
  const [org, setOrg] = useState("");
  const { rows, error, loading } = useList(baseUrl, `/hq/calls${org ? `?organization_id=${encodeURIComponent(org)}` : ""}`);
  return (
    <div className="space-y-3 pt-4">
      <Input className="max-w-xs" type="number" placeholder="Filter by organization id" value={org} onChange={(e) => setOrg(e.target.value)} />
      <State error={error} loading={loading} empty={rows.length === 0} />
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <Table>
            <TableHeader><TableRow><TableHead>When</TableHead><TableHead>Run</TableHead><TableHead>Workflow</TableHead><TableHead>Org</TableHead><TableHead>Mode</TableHead><TableHead>Seconds</TableHead><TableHead>Done</TableHead></TableRow></TableHeader>
            <TableBody>
              {rows.map((r) => (
                <TableRow key={String(r.id)}>
                  <TableCell>{fmtDate(r.created_at)}</TableCell><TableCell>{fmt(r.name)}</TableCell><TableCell>{fmt(r.workflow_name)}</TableCell>
                  <TableCell>{fmt(r.organization_id)}</TableCell><TableCell>{fmt(r.mode)}</TableCell>
                  <TableCell>{Math.round(Number(r.duration_seconds) || 0)}</TableCell><TableCell>{r.is_completed ? "yes" : "no"}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- demo requests
export function DemoPanel({ baseUrl, canWrite }: Props & { canWrite: boolean }) {
  const { rows, error, loading, reload } = useList(baseUrl, "/hq/demo-requests");
  const { err, run } = useAction(reload);
  return (
    <div className="space-y-3 pt-4">
      <Feedback err={err} note={null} />
      <State error={error} loading={loading} empty={rows.length === 0} />
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <Table>
            <TableHeader><TableRow><TableHead>When</TableHead><TableHead>Name</TableHead><TableHead>Email</TableHead><TableHead>Company</TableHead><TableHead>Phone</TableHead><TableHead>Message</TableHead><TableHead>Status</TableHead></TableRow></TableHeader>
            <TableBody>
              {rows.map((r) => (
                <TableRow key={String(r.id)}>
                  <TableCell>{fmtDate(r.created_at)}</TableCell><TableCell>{fmt(r.name)}</TableCell><TableCell>{fmt(r.email)}</TableCell>
                  <TableCell>{fmt(r.company)}</TableCell><TableCell>{fmt(r.phone)}</TableCell><TableCell className="max-w-xs truncate" title={String(r.message ?? "")}>{fmt(r.message)}</TableCell>
                  <TableCell>
                    {canWrite ? (
                      <select className={selectCls} aria-label="Demo status" value={String(r.status)} onChange={(e) => run(() => hqRequest(baseUrl, `/hq/demo-requests/${r.id}`, { method: "PATCH", body: { status: e.target.value } }))}>
                        {["NEW", "CONTACTED", "CONVERTED", "REJECTED"].map((s) => <option key={s} value={s}>{s}</option>)}
                      </select>
                    ) : fmt(r.status)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- partners
const ROLES = ["BILLING_ONLY", "SUPPORT_READONLY", "FULL_ADMIN"];

export function PartnersPanel({ baseUrl }: Props) {
  const admins = useList(baseUrl, "/hq/partners");
  const invites = useList(baseUrl, "/hq/partners/invites");
  const reloadAll = useCallback(async () => { await Promise.all([admins.reload(), invites.reload()]); }, [admins, invites]);
  const { err, note, run } = useAction(reloadAll);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState(ROLES[0]);

  return (
    <div className="space-y-6 pt-4">
      <form
        className="flex flex-wrap items-end gap-3 rounded-lg border p-4"
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            const res = await hqRequest<Row>(baseUrl, "/hq/partners/invites", { method: "POST", body: { email, role } });
            setEmail("");
            // Never claim an email went out unless the server confirms it did.
            window.alert(res.email_sent ? `Invite emailed to ${String(res.email)}.` : `Email is not configured. Share this activation link manually (shown once):\n\n${String(res.activation_url ?? "")}`);
          });
        }}
      >
        <div className="space-y-1"><Label htmlFor="pi-email">Partner email</Label><Input id="pi-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
        <div className="space-y-1"><Label htmlFor="pi-role">Role</Label>
          <select id="pi-role" className={`${selectCls} block`} value={role} onChange={(e) => setRole(e.target.value)}>
            {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </div>
        <Button type="submit">Send invite</Button>
      </form>
      <Feedback err={err} note={note} />

      <section>
        <h2 className="mb-2 font-medium">Admins</h2>
        <State error={admins.error} loading={admins.loading} empty={admins.rows.length === 0} />
        {admins.rows.length > 0 && (
          <Table>
            <TableHeader><TableRow><TableHead>Email</TableHead><TableHead>Role</TableHead><TableHead>Status</TableHead><TableHead /></TableRow></TableHeader>
            <TableBody>
              {admins.rows.map((a) => {
                const isSuper = a.role === "SUPER_ADMIN";
                return (
                  <TableRow key={String(a.id)}>
                    <TableCell>{fmt(a.email)}</TableCell>
                    <TableCell>
                      {isSuper ? "SUPER_ADMIN" : (
                        <select className={selectCls} aria-label="Role" value={String(a.role)} onChange={(e) => run(() => hqRequest(baseUrl, `/hq/partners/${a.id}`, { method: "PATCH", body: { role: e.target.value } }))}>
                          {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                        </select>
                      )}
                    </TableCell>
                    <TableCell>{fmt(a.status)}</TableCell>
                    <TableCell>
                      {!isSuper && (
                        <Button size="sm" variant="outline" onClick={() => run(() => hqRequest(baseUrl, `/hq/partners/${a.id}`, { method: "PATCH", body: { status: a.status === "ACTIVE" ? "DISABLED" : "ACTIVE" } }))}>
                          {a.status === "ACTIVE" ? "Disable" : "Enable"}
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </section>

      <section>
        <h2 className="mb-2 font-medium">Invites</h2>
        <State error={invites.error} loading={invites.loading} empty={invites.rows.length === 0} />
        {invites.rows.length > 0 && (
          <Table>
            <TableHeader><TableRow><TableHead>Email</TableHead><TableHead>Kind / role</TableHead><TableHead>Status</TableHead><TableHead>Expires</TableHead><TableHead>Email sent</TableHead><TableHead /></TableRow></TableHeader>
            <TableBody>
              {invites.rows.map((i) => (
                <TableRow key={String(i.id)}>
                  <TableCell>{fmt(i.email)}</TableCell><TableCell>{fmt(i.kind)} {i.role ? `· ${String(i.role)}` : ""}</TableCell>
                  <TableCell>{fmt(i.status)}</TableCell><TableCell>{fmtDate(i.expires_at)}</TableCell><TableCell>{i.email_sent ? "yes" : "no"}</TableCell>
                  <TableCell>{i.status === "PENDING" && <Button size="sm" variant="outline" onClick={() => run(() => hqRequest(baseUrl, `/hq/partners/invites/${i.id}`, { method: "DELETE" }))}>Revoke</Button>}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </section>
    </div>
  );
}

// ---------------------------------------------------------------- webhooks
export function WebhooksPanel({ baseUrl }: Props) {
  const hooks = useList(baseUrl, "/hq/webhooks");
  const deliveries = useList(baseUrl, "/hq/webhooks/deliveries?limit=30");
  const types = useList<string>(baseUrl, "/hq/webhooks/event-types");
  const reloadAll = useCallback(async () => { await Promise.all([hooks.reload(), deliveries.reload()]); }, [hooks, deliveries]);
  const { err, note, run } = useAction(reloadAll);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [events, setEvents] = useState<string[]>(["*"]);

  const toggle = (t: string) => setEvents((cur) => {
    const base = cur.filter((x) => x !== "*");
    if (t === "*") return ["*"];
    const next = base.includes(t) ? base.filter((x) => x !== t) : [...base, t];
    return next.length ? next : ["*"];
  });

  return (
    <div className="space-y-6 pt-4">
      <p className="text-sm text-muted-foreground">Signed webhooks (HMAC-SHA256) for self-hosted n8n or any automation. See docs/n8n-webhooks.md for verification.</p>
      <form
        className="space-y-3 rounded-lg border p-4"
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            const res = await hqRequest<Row>(baseUrl, "/hq/webhooks", { method: "POST", body: { name, url, events } });
            setName(""); setUrl(""); setEvents(["*"]);
            window.alert(`Signing secret (shown only once, copy it now):\n\n${String(res.secret)}`);
          });
        }}
      >
        <div className="grid gap-3 md:grid-cols-2">
          <div className="space-y-1"><Label htmlFor="wh-name">Name</Label><Input id="wh-name" required value={name} onChange={(e) => setName(e.target.value)} /></div>
          <div className="space-y-1"><Label htmlFor="wh-url">Endpoint URL (https)</Label><Input id="wh-url" type="url" required value={url} onChange={(e) => setUrl(e.target.value)} /></div>
        </div>
        <div className="flex flex-wrap gap-3 text-sm">
          {["*", ...types.rows].map((t) => (
            <label key={t} className="flex items-center gap-1">
              <input type="checkbox" checked={events.includes(t)} onChange={() => toggle(t)} />
              {t === "*" ? "all events" : t}
            </label>
          ))}
        </div>
        <Button type="submit">Add endpoint</Button>
      </form>
      <Feedback err={err} note={note} />

      <State error={hooks.error} loading={hooks.loading} empty={hooks.rows.length === 0} />
      {hooks.rows.length > 0 && (
        <Table>
          <TableHeader><TableRow><TableHead>Name</TableHead><TableHead>URL</TableHead><TableHead>Events</TableHead><TableHead>Secret</TableHead><TableHead>Enabled</TableHead><TableHead /></TableRow></TableHeader>
          <TableBody>
            {hooks.rows.map((h) => (
              <TableRow key={String(h.id)}>
                <TableCell>{fmt(h.name)}</TableCell><TableCell className="max-w-xs truncate" title={String(h.url)}>{fmt(h.url)}</TableCell>
                <TableCell>{Array.isArray(h.events) ? (h.events as string[]).join(", ") : fmt(h.events)}</TableCell>
                <TableCell>{fmt(h.secret_hint)}</TableCell><TableCell>{h.enabled ? "yes" : "no"}</TableCell>
                <TableCell className="space-x-2 whitespace-nowrap">
                  <Button size="sm" variant="outline" onClick={() => run(() => hqRequest(baseUrl, `/hq/webhooks/${h.id}/test`, { method: "POST" }), "Test event queued.")}>Test</Button>
                  <Button size="sm" variant="outline" onClick={() => run(async () => {
                    const res = await hqRequest<Row>(baseUrl, `/hq/webhooks/${h.id}/rotate-secret`, { method: "POST" });
                    window.alert(`New signing secret (shown only once):\n\n${String(res.secret)}`);
                  })}>Rotate secret</Button>
                  {Boolean(h.enabled) && <Button size="sm" variant="outline" onClick={() => run(() => hqRequest(baseUrl, `/hq/webhooks/${h.id}`, { method: "DELETE" }))}>Disable</Button>}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      <section>
        <h2 className="mb-2 font-medium">Recent deliveries</h2>
        <State error={deliveries.error} loading={deliveries.loading} empty={deliveries.rows.length === 0} />
        {deliveries.rows.length > 0 && (
          <Table>
            <TableHeader><TableRow><TableHead>When</TableHead><TableHead>Endpoint</TableHead><TableHead>Event</TableHead><TableHead>Status</TableHead><TableHead>Attempts</TableHead><TableHead>Last response</TableHead></TableRow></TableHeader>
            <TableBody>
              {deliveries.rows.map((d) => (
                <TableRow key={String(d.id)}>
                  <TableCell>{fmtDate(d.created_at)}</TableCell><TableCell>{fmt(d.endpoint)}</TableCell><TableCell>{fmt(d.event_type)}</TableCell>
                  <TableCell>{fmt(d.status)}</TableCell><TableCell>{fmt(d.attempts)}</TableCell><TableCell className="max-w-xs truncate">{fmt(d.last_error ?? d.response_status)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </section>
    </div>
  );
}

// ---------------------------------------------------------------- audit
export function AuditPanel({ baseUrl }: Props) {
  const { rows, error, loading } = useList(baseUrl, "/hq/audit?limit=100");
  return (
    <div className="space-y-3 pt-4">
      <State error={error} loading={loading} empty={rows.length === 0} />
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <Table>
            <TableHeader><TableRow><TableHead>When</TableHead><TableHead>Actor</TableHead><TableHead>Action</TableHead><TableHead>Target</TableHead></TableRow></TableHeader>
            <TableBody>
              {rows.map((a) => (
                <TableRow key={String(a.id)}>
                  <TableCell>{fmtDate(a.created_at)}</TableCell><TableCell>{fmt(a.actor_email)}</TableCell><TableCell>{fmt(a.action)}</TableCell>
                  <TableCell>{fmt(a.target_type)} {a.target_id ? `#${String(a.target_id)}` : ""}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- plans
const EMPTY_PLAN = { name: "", description: "", price: "", currency: "INR", validity_days: "30", monthly_minutes_quota: "" };

export function PlansPanel({ baseUrl, canWrite }: Props & { canWrite: boolean }) {
  const { rows, error, loading, reload } = useList<Plan>(baseUrl, "/hq/plans");
  const { err, note, run } = useAction(reload);
  const [form, setForm] = useState(EMPTY_PLAN);
  const [editing, setEditing] = useState<Plan | null>(null);

  function body(extra: Record<string, unknown> = {}) {
    return {
      name: form.name,
      description: form.description || null,
      amount_minor: Math.round(Number(form.price) * 100),
      currency: form.currency,
      validity_days: Number(form.validity_days),
      monthly_minutes_quota: form.monthly_minutes_quota ? Number(form.monthly_minutes_quota) : null,
      sort_order: editing?.sort_order ?? 0,
      ...extra,
    };
  }

  function startEdit(p: Plan) {
    setEditing(p);
    setForm({
      name: p.name,
      description: p.description ?? "",
      price: (p.amount_minor / 100).toString(),
      currency: p.currency,
      validity_days: String(p.validity_days),
      monthly_minutes_quota: p.monthly_minutes_quota === null ? "" : String(p.monthly_minutes_quota),
    });
  }

  return (
    <div className="space-y-4 pt-4">
      <p className="text-sm text-muted-foreground">
        Plans are private: clients see them only after signing in. Assign a plan to a client in the Clients tab, or leave it open so they choose.
      </p>
      <Feedback err={err} note={note} />
      <State error={error} loading={loading} empty={rows.length === 0} />
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Plan</TableHead><TableHead>Price</TableHead><TableHead>Validity</TableHead>
                <TableHead>Monthly minutes</TableHead><TableHead>Status</TableHead><TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((p) => (
                <TableRow key={p.id}>
                  <TableCell>{p.name}{p.description ? <div className="text-xs text-muted-foreground">{p.description}</div> : null}</TableCell>
                  <TableCell>{money(p.amount_minor, p.currency)}</TableCell>
                  <TableCell>{p.validity_days} days</TableCell>
                  <TableCell>{p.monthly_minutes_quota === null ? "Unlimited" : p.monthly_minutes_quota}</TableCell>
                  <TableCell>{p.is_active ? "Active" : "Hidden"}</TableCell>
                  <TableCell className="space-x-2 whitespace-nowrap">
                    {canWrite && <Button size="sm" variant="outline" onClick={() => startEdit(p)}>Edit</Button>}
                    {canWrite && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => run(() => hqRequest(baseUrl, `/hq/plans/${p.id}`, {
                          method: "PUT",
                          body: { ...p, is_active: !p.is_active },
                        }), p.is_active ? "Plan hidden from clients." : "Plan is now offered to clients.")}
                      >
                        {p.is_active ? "Hide" : "Show"}
                      </Button>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {canWrite && (
        <form
          className="grid gap-3 rounded-lg border p-4 md:grid-cols-6"
          onSubmit={(e) => {
            e.preventDefault();
            const target = editing;
            void run(async () => {
              if (target) await hqRequest(baseUrl, `/hq/plans/${target.id}`, { method: "PUT", body: body({ is_active: target.is_active }) });
              else await hqRequest(baseUrl, "/hq/plans", { method: "POST", body: body() });
              setForm(EMPTY_PLAN);
              setEditing(null);
            }, target ? "Plan updated." : "Plan created.");
          }}
        >
          <div className="space-y-1 md:col-span-2"><Label htmlFor="pn-name">Plan name</Label><Input id="pn-name" required minLength={2} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
          <div className="space-y-1"><Label htmlFor="pn-price">Price</Label><Input id="pn-price" type="number" min={1} step="0.01" required value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} /></div>
          <div className="space-y-1"><Label htmlFor="pn-cur">Currency</Label>
            <select id="pn-cur" className={`${selectCls} w-full`} value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value })}>
              <option value="INR">INR</option><option value="USD">USD</option>
            </select>
          </div>
          <div className="space-y-1"><Label htmlFor="pn-days">Validity (days)</Label><Input id="pn-days" type="number" min={1} required value={form.validity_days} onChange={(e) => setForm({ ...form, validity_days: e.target.value })} /></div>
          <div className="space-y-1"><Label htmlFor="pn-min">Monthly minutes</Label><Input id="pn-min" type="number" min={0} placeholder="Unlimited" value={form.monthly_minutes_quota} onChange={(e) => setForm({ ...form, monthly_minutes_quota: e.target.value })} /></div>
          <div className="space-y-1 md:col-span-4"><Label htmlFor="pn-desc">Description</Label><Input id="pn-desc" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></div>
          <div className="flex items-end gap-2 md:col-span-2">
            <Button type="submit">{editing ? `Save "${editing.name}"` : "Create plan"}</Button>
            {editing && <Button type="button" variant="ghost" onClick={() => { setEditing(null); setForm(EMPTY_PLAN); }}>Cancel</Button>}
          </div>
        </form>
      )}
    </div>
  );
}
