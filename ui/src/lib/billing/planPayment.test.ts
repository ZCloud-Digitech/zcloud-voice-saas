import { afterEach, describe, expect, it, vi } from "vitest";

import { formatPrice, openCheckout } from "./planPayment";

afterEach(() => {
  delete (window as unknown as { Razorpay?: unknown }).Razorpay;
});

describe("planPayment", () => {
  it("formats minor units as currency", () => {
    expect(formatPrice(99900, "INR")).toMatch(/999/);
    expect(formatPrice(1050, "USD")).toMatch(/10\.50/);
  });

  it("opens Razorpay with the server-created order and resolves with the signed result", async () => {
    const opened = vi.fn();
    let options: Record<string, unknown> = {};
    class FakeRazorpay {
      constructor(o: Record<string, unknown>) {
        options = o;
      }
      on() {}
      open() {
        opened();
        (options.handler as (r: unknown) => void)({
          razorpay_order_id: "order_1",
          razorpay_payment_id: "pay_1",
          razorpay_signature: "sig",
        });
      }
    }
    (window as unknown as { Razorpay: unknown }).Razorpay = FakeRazorpay;

    const result = await openCheckout(
      { order_id: "order_1", amount: 49900, currency: "INR", key_id: "rzp_test_1", plan_name: "Starter" },
      { email: "a@b.co" },
    );
    expect(opened).toHaveBeenCalled();
    expect(options).toMatchObject({ key: "rzp_test_1", order_id: "order_1", amount: 49900, currency: "INR" });
    expect(result.razorpay_signature).toBe("sig");
  });

  it("rejects when the customer closes the payment window", async () => {
    class FakeRazorpay {
      private o: Record<string, unknown>;
      constructor(o: Record<string, unknown>) {
        this.o = o;
      }
      on() {}
      open() {
        ((this.o.modal as { ondismiss: () => void }).ondismiss)();
      }
    }
    (window as unknown as { Razorpay: unknown }).Razorpay = FakeRazorpay;
    await expect(
      openCheckout({ order_id: "o", amount: 1, currency: "INR", key_id: "k", plan_name: "p" }, {}),
    ).rejects.toThrow(/cancelled/);
  });
});
