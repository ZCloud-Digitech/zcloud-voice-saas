"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { BrandLogo } from "@/components/BrandLogo";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { HqApiError, type HqProfile, hqRequest, hqSession, useHqBackendUrl } from "@/lib/hq/client";

import { DemoStudioPanel } from "./demo-studio";
import { AuditPanel, CallsPanel, ClientsPanel, DemoPanel, PartnersPanel, PlansPanel, SummaryCards, WebhooksPanel } from "./panels";

export default function HqDashboard() {
  const router = useRouter();
  const baseUrl = useHqBackendUrl();
  const [profile, setProfile] = useState<HqProfile | null>(null);
  const [denied, setDenied] = useState(false);

  const verify = useCallback(async () => {
    if (!hqSession.token()) {
      router.replace("/hq-admin/login");
      return;
    }
    try {
      const me = await hqRequest<HqProfile>(baseUrl, "/hq/auth/me");
      hqSession.save(hqSession.token() as string, me);
      setProfile(me);
    } catch (e) {
      hqSession.clear();
      if (e instanceof HqApiError && e.status === 404) setDenied(true);
      else router.replace("/hq-admin/login");
    }
  }, [baseUrl, router]);

  useEffect(() => {
    void verify();
  }, [verify]);

  if (denied) return <p className="p-8">Not found.</p>;
  if (!profile) return <p className="p-8 text-sm text-muted-foreground">Loading…</p>;

  const can = (p: string) => profile.permissions.includes(p);
  const tabs = [
    can("clients:read") && { id: "clients", label: "Clients" },
    can("clients:read") && { id: "plans", label: "Plans" },
    can("calls:read") && { id: "calls", label: "Call logs" },
    can("demo:read") && { id: "demo", label: "Demo requests" },
    can("demo:write") && { id: "studio", label: "Live Demo Studio" },
    can("partners:manage") && { id: "partners", label: "Partners" },
    can("webhooks:manage") && { id: "webhooks", label: "Webhooks" },
    can("audit:read") && { id: "audit", label: "Audit" },
  ].filter(Boolean) as { id: string; label: string }[];

  return (
    <div className="mx-auto max-w-6xl px-4 py-6">
      <header className="mb-6 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <BrandLogo className="h-7" />
          <span className="text-sm text-muted-foreground">HQ · 24/7 AI Call Agent</span>
        </div>
        <div className="flex items-center gap-3 text-sm">
          <span>{profile.email} · {profile.role.replace(/_/g, " ").toLowerCase()}</span>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              hqSession.clear();
              router.replace("/hq-admin/login");
            }}
          >
            Sign out
          </Button>
        </div>
      </header>

      {can("clients:read") && <SummaryCards baseUrl={baseUrl} />}

      {tabs.length > 0 && (
        <Tabs defaultValue={tabs[0].id} className="mt-6">
          <TabsList>
            {tabs.map((t) => (
              <TabsTrigger key={t.id} value={t.id}>{t.label}</TabsTrigger>
            ))}
          </TabsList>
          {can("clients:read") && (
            <TabsContent value="clients"><ClientsPanel baseUrl={baseUrl} can={can} /></TabsContent>
          )}
          {can("clients:read") && (
            <TabsContent value="plans"><PlansPanel baseUrl={baseUrl} canWrite={can("billing:write")} /></TabsContent>
          )}
          {can("calls:read") && <TabsContent value="calls"><CallsPanel baseUrl={baseUrl} /></TabsContent>}
          {can("demo:read") && <TabsContent value="demo"><DemoPanel baseUrl={baseUrl} canWrite={can("demo:write")} /></TabsContent>}
          {can("demo:write") && <TabsContent value="studio"><DemoStudioPanel baseUrl={baseUrl} /></TabsContent>}
          {can("partners:manage") && <TabsContent value="partners"><PartnersPanel baseUrl={baseUrl} /></TabsContent>}
          {can("webhooks:manage") && <TabsContent value="webhooks"><WebhooksPanel baseUrl={baseUrl} /></TabsContent>}
          {can("audit:read") && <TabsContent value="audit"><AuditPanel baseUrl={baseUrl} /></TabsContent>}
        </Tabs>
      )}
    </div>
  );
}
