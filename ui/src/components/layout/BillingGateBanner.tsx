"use client";

import { AlertTriangle } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { useAuth } from "@/lib/auth";
import type { BillingOverview } from "@/lib/billing/planPayment";
import { hqRequest, useHqBackendUrl } from "@/lib/hq/client";

/** Shown to clients whose account is not active yet (self-signed-up and unpaid, or suspended). */
export function BillingGateBanner() {
  const auth = useAuth();
  const baseUrl = useHqBackendUrl();
  const pathname = usePathname();
  const [state, setState] = useState<BillingOverview | null>(null);

  useEffect(() => {
    if (auth.loading || !auth.isAuthenticated) return;
    let alive = true;
    (async () => {
      try {
        const token = await auth.getAccessToken();
        const me = await hqRequest<BillingOverview>(baseUrl, "/billing/me", { token });
        if (alive) setState(me);
      } catch {
        if (alive) setState(null); // never block the app because this check failed
      }
    })();
    return () => {
      alive = false;
    };
    // Re-check after navigating (e.g. coming back from the payment page).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auth.loading, auth.isAuthenticated, baseUrl, pathname]);

  if (!state || state.account_status === "ACTIVE") return null;
  const suspended = state.account_status === "SUSPENDED";
  return (
    <div
      role="status"
      className="border-b border-amber-300 bg-amber-50 px-4 py-2.5 text-sm text-amber-950 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-100"
    >
      <div className="flex flex-wrap items-center gap-2">
        <AlertTriangle className="h-4 w-4 shrink-0" />
        {suspended ? (
          <span>This account is suspended. Please contact {state.support_email}.</span>
        ) : (
          <span>
            Your account is waiting for payment. Voice agents, campaigns and live calls are locked until you{" "}
            <Link href="/plan" className="font-medium underline">choose a plan</Link> or Z Cloud Digitech activates you.
          </span>
        )}
      </div>
    </div>
  );
}
