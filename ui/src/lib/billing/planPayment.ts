// Client side of /api/v1/billing/*: plan listing and Razorpay Checkout.
// Razorpay's checkout script is loaded only when a customer actually starts a payment.

export interface PlanOption {
  id: number;
  name: string;
  description: string | null;
  amount_minor: number;
  currency: string;
  validity_days: number;
  monthly_minutes_quota: number | null;
}

export interface BillingOverview {
  account_status: "ACTIVE" | "PENDING" | "SUSPENDED" | string;
  payment_required: boolean;
  plan_name: string | null;
  plan_expires_at: string | null;
  assigned_plan_id: number | null;
  plans: PlanOption[];
  online_payment_enabled: boolean;
  support_email: string;
}

export interface CheckoutOrder {
  order_id: string;
  amount: number;
  currency: string;
  key_id: string;
  plan_name: string;
}

export interface CheckoutResult {
  razorpay_order_id: string;
  razorpay_payment_id: string;
  razorpay_signature: string;
}

interface RazorpayInstance {
  open: () => void;
  on: (event: string, handler: (response: { error?: { description?: string } }) => void) => void;
}
type RazorpayCtor = new (options: Record<string, unknown>) => RazorpayInstance;

const CHECKOUT_SRC = "https://checkout.razorpay.com/v1/checkout.js";

export function formatPrice(amountMinor: number, currency: string): string {
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(amountMinor / 100);
  } catch {
    return `${currency} ${(amountMinor / 100).toFixed(2)}`;
  }
}

export function loadRazorpay(): Promise<RazorpayCtor> {
  const existing = (window as unknown as { Razorpay?: RazorpayCtor }).Razorpay;
  if (existing) return Promise.resolve(existing);
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = CHECKOUT_SRC;
    script.async = true;
    script.onload = () => {
      const ctor = (window as unknown as { Razorpay?: RazorpayCtor }).Razorpay;
      if (ctor) resolve(ctor);
      else reject(new Error("Payment window could not be loaded."));
    };
    script.onerror = () => reject(new Error("Payment window could not be loaded. Check your connection and try again."));
    document.head.appendChild(script);
  });
}

/** Opens Razorpay Checkout for a server-created order. Resolves with the signed result, rejects on dismiss/failure. */
export async function openCheckout(order: CheckoutOrder, prefill: { email?: string }): Promise<CheckoutResult> {
  const Razorpay = await loadRazorpay();
  return new Promise<CheckoutResult>((resolve, reject) => {
    const rz = new Razorpay({
      key: order.key_id || process.env.NEXT_PUBLIC_RAZORPAY_KEY_ID,
      order_id: order.order_id,
      amount: order.amount,
      currency: order.currency,
      name: "Z Cloud Voice",
      description: order.plan_name,
      prefill: { email: prefill.email },
      handler: (response: CheckoutResult) => resolve(response),
      modal: { ondismiss: () => reject(new Error("Payment was cancelled.")) },
    });
    rz.on("payment.failed", (r) => reject(new Error(r.error?.description || "Payment failed.")));
    rz.open();
  });
}
