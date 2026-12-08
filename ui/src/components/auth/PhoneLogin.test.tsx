import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PhoneLogin } from "./PhoneLogin";

const hqRequest = vi.hoisted(() => vi.fn());
vi.mock("@/lib/hq/client", () => ({ hqRequest, useHqBackendUrl: () => "http://api.test" }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeEach(() => hqRequest.mockReset());

describe("PhoneLogin", () => {
  it("says so plainly when WhatsApp is not configured", async () => {
    hqRequest.mockResolvedValue({ enabled: false });
    render(<PhoneLogin />);
    expect(await screen.findByText(/not configured on this server/i)).toBeTruthy();
    expect(screen.queryByLabelText(/WhatsApp number/i)).toBeNull();
  });

  it("asks for the code after the number is submitted", async () => {
    hqRequest.mockImplementation((...args: unknown[]) =>
      Promise.resolve(String(args[1]).endsWith("/config") ? { enabled: true } : { message: "sent" }),
    );
    render(<PhoneLogin />);
    const input = await screen.findByLabelText(/WhatsApp number/i);
    fireEvent.change(input, { target: { value: "+919876543210" } });
    await waitFor(() => expect((screen.getByRole("button", { name: /send code/i }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: /send code/i }));
    expect(await screen.findByLabelText(/6-digit code/i)).toBeTruthy();
    expect(hqRequest).toHaveBeenCalledWith(
      "http://api.test",
      "/auth/phone/request-otp",
      expect.objectContaining({ body: { phone: "+919876543210", purpose: "login" } }),
    );
  });
});
