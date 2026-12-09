import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/agent-architect/AgentArchitectWizard", () => ({ AgentArchitectWizard: () => <div>Architect wizard</div> }));
vi.mock("@/components/layout/PageShell", () => ({ PageShell: ({ children }: { children: React.ReactNode }) => <main>{children}</main> }));

import CreateWorkflowPage from "./page";

describe("/workflow/create", () => {
    it("renders the agent architect wizard", () => {
        render(<CreateWorkflowPage />);
        expect(screen.getByText("Architect wizard")).toBeTruthy();
    });
});
