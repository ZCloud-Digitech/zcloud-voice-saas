'use client';

import Link from 'next/link';

import { DograhAccountConnectFlow } from '@/components/model-connections/DograhAccountConnect';
import { Button } from '@/components/ui/button';
import { useCreateBlankWorkflow } from '@/components/workflow/useCreateBlankWorkflow';
import { useAppConfig } from '@/context/AppConfigContext';

type BuilderDograhGateProps = {
    reason: 'missing' | 'invalid';
    onConnected: () => Promise<void> | void;
    // Creating a new agent can fall back to the canvas; editing one already has it.
    offerBlankCanvas: boolean;
};

/**
 * Shown in place of the builder's composer when the organization has no
 * Dograh key the builder can run on, so nobody writes a request that can
 * only fail.
 */
export function BuilderDograhGate({ reason, onConnected, offerBlankCanvas }: BuilderDograhGateProps) {
    const { config } = useAppConfig();
    const selfHosted = config?.deploymentMode === 'oss';
    const { createBlankWorkflow, isCreating, ready } = useCreateBlankWorkflow();

    const title = reason === 'invalid'
        ? (selfHosted ? 'Reconnect your Z Cloud account' : 'Check your Z Cloud connection')
        : 'Agent builder runs on Z Cloud models';
    const description = selfHosted
        ? (reason === 'invalid'
            ? "This installation's key is no longer accepted. Reconnect your Z Cloud account to keep using the agent builder."
            : 'Connect a Z Cloud account to use the agent builder.')
        : (reason === 'invalid'
            ? "This organization's Z Cloud key is no longer accepted. Check the Z Cloud connection on the Models page."
            : 'This organization has no Z Cloud connection. Add one on the Models page to use the agent builder.');

    return <div role="region" aria-label="Agent builder setup" className="space-y-4 rounded-xl border bg-background p-5 text-left">
        <div>
            <h2 className="text-base font-medium">{title}</h2>
            <p className="mt-1 text-sm text-muted-foreground">{description}</p>
        </div>
        {selfHosted
            ? <DograhAccountConnectFlow onConnected={onConnected} />
            : <Button asChild variant="outline"><Link href="/model-configurations">Open Models page</Link></Button>}
        {offerBlankCanvas && <p className="text-sm text-muted-foreground">
            Prefer to build it yourself?{' '}
            <button type="button" className="font-medium text-foreground underline underline-offset-4 disabled:opacity-50" disabled={isCreating || !ready} onClick={() => void createBlankWorkflow()}>
                {isCreating ? 'Creating…' : 'Start from a blank canvas'}
            </button>
        </p>}
    </div>;
}
