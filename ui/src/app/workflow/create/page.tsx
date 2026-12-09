"use client";

import { AgentArchitectWizard } from '@/components/agent-architect/AgentArchitectWizard';
import { PageShell } from '@/components/layout/PageShell';

export default function CreateWorkflowPage() {
    return <PageShell className="py-8 md:px-8">
        <AgentArchitectWizard />
    </PageShell>;
}
