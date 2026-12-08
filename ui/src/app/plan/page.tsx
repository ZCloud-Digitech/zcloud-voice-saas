"use client";

import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { PhoneLinkCard } from "@/components/account/PhoneLinkCard";
import { PageLayout } from "@/components/layout/PageLayout";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth";
import {
  type BillingOverview,
  type CheckoutOrder,
  formatPrice,
  openCheckout,
  type PlanOption,
} from "@/lib/billing/planPayment";
import { hqRequest, useHqBackendUrl } from "@/lib/hq/client";

const STATUS_COPY: Record<string, { label: string; text: string }> = {
  ACTIVE: { label: "Active", text: "Your account is active. You can create agents, run campaigns and take live calls." },
  PENDING: {
    label: "Payment required",
    text: "Choose a plan below to start creating voice agents, launching campaigns and taking live calls. You can still browse your account until then.",
  },
  SUSPENDED: { label: "Suspended", text: "This account is suspended. Please contact Z Cloud Digitech support." },
};

export default function PlanPage() {
  const auth = useAuth();
  const baseUrl = useHqBackendUrl();
  const [data, setData] = useState<BillingOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busyPlan, setBusyPlan] = useState<number | null>(null);
  const email = (auth.user as { email?: string } | null)?.email;

  const call = useCallback(
    async <T,>(path: string, body?: unknown): Promise<T> => {
      const token = await auth.getAccessToken();
      return hqRequest<T>(baseUrl, path, { method: body === undefined ? "GET" : "POST", body, token, auth: true });
    },
    [auth, baseUrl],
  );

  const load = useCallback(async () => {
    try {
      setData(await call<BillingOverview>("/billing/me"));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load your plan.");
    }
  }, [call]);

  useEffect(() => {
    if (auth.loading) return;
    void load();
  }, [auth.loading, load]);

  async function pay(plan: PlanOption) {
    setBusyPlan(plan.id);
    try {
      const order = await call<CheckoutOrder>("/billing/razorpay/create-order", { plan_id: plan.id });
      const result = await openCheckout(order, { email });
      const next = await call<BillingOverview>("/billing/razorpay/verify", result);
      setData(next);
      toast.success("Payment received. Your account is active.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Payment could not be completed.");
      void load();
    } finally {
      setBusyPlan(null);
    }
  }

  const status = data ? STATUS_COPY[data.account_status] ?? { label: data.account_status, text: "" } : null;

  return (
    <PageLayout title="Plan & Payment" description="Your account status, plan and payment." width="narrow">
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {data && status && (
        <>
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-3">
                Account <Badge variant={data.account_status === "ACTIVE" ? "default" : "secondary"}>{status.label}</Badge>
              </CardTitle>
              <CardDescription>{status.text}</CardDescription>
            </CardHeader>
            {(data.plan_name || data.plan_expires_at) && (
              <CardContent className="text-sm">
                <p>Current plan: <strong>{data.plan_name ?? "—"}</strong></p>
                {data.plan_expires_at && <p>Valid until: {new Date(data.plan_expires_at).toLocaleDateString()}</p>}
              </CardContent>
            )}
          </Card>

          {data.account_status !== "SUSPENDED" && (
            <Card>
              <CardHeader>
                <CardTitle>{data.payment_required ? "Pick a plan" : "Renew or change plan"}</CardTitle>
                {!data.online_payment_enabled && (
                  <CardDescription>
                    Online payment is not available right now. Write to{" "}
                    <a className="underline" href={`mailto:${data.support_email}`}>{data.support_email}</a> and we will activate your account.
                  </CardDescription>
                )}
              </CardHeader>
              <CardContent className="space-y-3">
                {data.plans.length === 0 && (
                  <p className="text-sm text-muted-foreground">
                    No plan has been offered to your account yet. Please contact{" "}
                    <a className="underline" href={`mailto:${data.support_email}`}>{data.support_email}</a>.
                  </p>
                )}
                {data.plans.map((p) => (
                  <div key={p.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border p-4">
                    <div>
                      <p className="font-medium">{p.name}</p>
                      {p.description && <p className="text-sm text-muted-foreground">{p.description}</p>}
                      <p className="text-sm text-muted-foreground">
                        {p.validity_days} days · {p.monthly_minutes_quota === null ? "unlimited" : p.monthly_minutes_quota} minutes / month
                      </p>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-lg font-semibold">{formatPrice(p.amount_minor, p.currency)}</span>
                      {data.online_payment_enabled && (
                        <Button onClick={() => void pay(p)} disabled={busyPlan !== null}>
                          {busyPlan === p.id ? "Opening…" : "Pay now"}
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}
        </>
      )}
      <PhoneLinkCard call={call} />
    </PageLayout>
  );
}
