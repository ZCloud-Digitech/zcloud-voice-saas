import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BillingGateBanner } from "./BillingGateBanner";

const hqRequest = vi.hoisted(() => vi.fn());
vi.mock("@/lib/hq/client", () => ({ hqRequest, useHqBackendUrl: () => "http://api.test" }));
vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ loading: false, isAuthenticated: true, getAccessToken: async () => "tok" }),
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/overview" }));

beforeEach(() => hqRequest.mockReset());

describe("BillingGateBanner", () => {
  it("tells unpaid clients that agents, campaigns and calls are locked and links to the plan page", async () => {
    hqRequest.mockResolvedValue({ account_status: "PENDING", support_email: "help@z.test" });
    render(<BillingGateBanner />);
    expect(await screen.findByText(/waiting for payment/i)).toBeTruthy();
    expect(screen.getByRole("link", { name: /choose a plan/i }).getAttribute("href")).toBe("/plan");
  });

  it("shows nothing for active accounts", async () => {
    hqRequest.mockResolvedValue({ account_status: "ACTIVE", support_email: "help@z.test" });
    const { container } = render(<BillingGateBanner />);
    await waitFor(() => expect(hqRequest).toHaveBeenCalled());
    expect(container.innerHTML).toBe("");
  });

  it("renders nothing when the check returns nothing usable", async () => {
    hqRequest.mockResolvedValue(undefined);
    const { container } = render(<BillingGateBanner />);
    await waitFor(() => expect(hqRequest).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20)); // let the failure settle
    expect(container.innerHTML).toBe("");
  });
});
