import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("@/client/client.gen", () => ({ client: { get: mocks.get, post: mocks.post } }));

import { ZC_KEY_PATTERN, ZCloudActivationCard } from "./ZCloudActivationCard";

const KEY = "zc_live_" + "a".repeat(32);

beforeEach(() => {
    mocks.get.mockReset().mockResolvedValue({ data: { has_key: false, key_prefix: null } });
    mocks.post.mockReset();
});

describe("ZCloudActivationCard", () => {
    it("recognises only zc_live_ keys", () => {
        expect(ZC_KEY_PATTERN.test(KEY)).toBe(true);
        expect(ZC_KEY_PATTERN.test("dgr_" + "a".repeat(32))).toBe(false);
        expect(ZC_KEY_PATTERN.test("zc_live_short")).toBe(false);
    });

    it("keeps Activate disabled until the key looks valid, with no vendor key fields", () => {
        render(<ZCloudActivationCard />);
        const button = screen.getByRole("button", { name: "Activate" });
        expect((button as HTMLButtonElement).disabled).toBe(true);
        fireEvent.change(screen.getByLabelText("Z Cloud API key"), { target: { value: KEY } });
        expect((button as HTMLButtonElement).disabled).toBe(false);
        expect(screen.queryByText(/openai|deepgram|sarvam/i)).toBeNull();
    });

    it("activates and shows the active badge", async () => {
        mocks.post.mockResolvedValue({ data: { valid: true, key_prefix: "zc_live_ab12" } });
        render(<ZCloudActivationCard />);
        fireEvent.change(screen.getByLabelText("Z Cloud API key"), { target: { value: KEY } });
        fireEvent.click(screen.getByRole("button", { name: "Activate" }));
        await waitFor(() => expect(screen.getByRole("status").textContent).toContain("Active · zc_live_ab12"));
        expect(mocks.post.mock.calls[0][0].body).toMatchObject({ api_key: KEY, language: "English" });
    });

    it("explains an inactive subscription", async () => {
        mocks.post.mockResolvedValue({ error: { detail: { reason: "subscription_inactive" } } });
        render(<ZCloudActivationCard />);
        fireEvent.change(screen.getByLabelText("Z Cloud API key"), { target: { value: KEY } });
        fireEvent.click(screen.getByRole("button", { name: "Activate" }));
        expect((await screen.findByRole("alert")).textContent).toContain("not active");
    });
});
