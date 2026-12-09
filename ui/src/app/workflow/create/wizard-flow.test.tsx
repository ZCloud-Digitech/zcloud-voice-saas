import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/components/layout/PageShell", () => ({ PageShell: ({ children }: { children: React.ReactNode }) => <main>{children}</main> }));

const api = { questions: vi.fn(), summary: vi.fn(), build: vi.fn() };
vi.mock("@/components/agent-architect/api", async (orig) => ({
    ...(await orig<typeof import("@/components/agent-architect/api")>()),
    useArchitectApi: () => api,
}));

import CreateWorkflowPage from "./page";

const opts = (id: string) => ["a", "b", "c"].map((k) => ({ id: `${id}-${k}`, label: `${id} ${k.toUpperCase()}`, description: `${id} option ${k}` }));
const QUESTIONS = ["direction", "goal", "escalation", "tone"].map((id) => ({ id, text: `Question ${id}?`, allow_custom: true, options: opts(id) }));

describe("/workflow/create — full wizard step-through", () => {
    beforeEach(() => {
        Object.values(api).forEach((f) => f.mockReset());
        push.mockReset();
        api.questions.mockResolvedValue({ domain: "clinic", domain_label: "Clinic", language: "tamil", questions: QUESTIONS });
        api.summary.mockResolvedValue({
            domain: "clinic", language: "tamil", direction: "direction-a",
            requirements: [{ label: "Business type", value: "Clinic / Hospital" }],
            assumptions: ["Business hours come from your settings."],
        });
        api.build.mockResolvedValue({
            workflow_id: 42, name: "Asha · Clinic", languages: ["Tamil"], direction: "inbound",
            breakdown: [{ id: "b0", title: "Greeting", body: "Greets callers" }],
            still_to_configure: [{ id: "phone", label: "Connect a phone number", detail: "Attach a number", href: "/telephony-configurations" }],
        });
    });
    afterEach(cleanup);

    it("prompt + language -> 4 answers -> requirements -> approve & build -> blueprint -> studio", async () => {
        render(<CreateWorkflowPage />);

        // Step 1: prompt + language
        const next = screen.getByText("Continue").closest("button") as HTMLButtonElement;
        expect(next.disabled).toBe(true);
        fireEvent.change(screen.getByLabelText("Describe your agent"), { target: { value: "A clinic receptionist for Chennai patients" } });
        fireEvent.click(screen.getByRole("radio", { name: "Tamil" }));
        fireEvent.click(screen.getByText("Continue"));

        // Step 2: four MCQ answers, one of them custom
        await screen.findByText("Four quick questions");
        expect(api.questions).toHaveBeenCalledWith(expect.objectContaining({ language: "tamil" }));
        const review = screen.getByText("Review requirements").closest("button") as HTMLButtonElement;
        expect(review.disabled).toBe(true);
        for (const id of ["direction", "escalation", "tone"]) fireEvent.click(screen.getByRole("radio", { name: new RegExp(`${id} A`) }));
        fireEvent.click(screen.getAllByRole("radio", { name: "Write my own answer" })[1]);
        fireEvent.change(screen.getByLabelText(/Your own answer: Question goal/), { target: { value: "Only dental enquiries" } });
        expect(review.disabled).toBe(false);
        fireEvent.click(review);

        // Step 3: requirements & assumptions confirmation gate (nothing built yet)
        await screen.findByText("Assumptions to confirm");
        expect(screen.getByText("Business hours come from your settings.")).toBeTruthy();
        expect(api.summary.mock.calls[0][0].answers.goal).toEqual({ option_id: "custom", custom: "Only dental enquiries" });
        expect(api.build).not.toHaveBeenCalled();

        // Step 4: approve & build -> blueprint
        fireEvent.click(screen.getByText("Approve & Build Agent"));
        await screen.findByText("What Your Agent Will Do");
        expect(api.build).toHaveBeenCalledTimes(1);
        expect(screen.getByText("Greeting")).toBeTruthy();
        expect(screen.getByText("Connect a phone number").getAttribute("href")).toBe("/telephony-configurations");

        fireEvent.click(screen.getByText("Open Agent Studio"));
        expect(push).toHaveBeenCalledWith("/workflow/42?view=canvas");
    });
});
