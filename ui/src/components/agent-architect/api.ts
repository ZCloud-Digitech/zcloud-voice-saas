'use client';

import { useCallback } from 'react';

import { useAppConfig } from '@/context/AppConfigContext';
import { resolveBrowserBackendUrl } from '@/lib/apiClient';
import { useAuth } from '@/lib/auth';

export type Option = { id: string; label: string; description: string };
export type Question = { id: string; text: string; allow_custom: boolean; options: Option[] };
export type Answer = { option_id?: string | null; custom?: string | null };
export type Answers = Record<string, Answer>;

export type ArchitectInput = {
    prompt: string;
    language: string;
    industry?: string | null;
    answers: Answers;
    agent_name?: string | null;
    revision_notes?: string | null;
};

export type QuestionsResult = { domain: string; domain_label: string; language: string; questions: Question[] };
export type SummaryResult = {
    domain: string; language: string; direction: string;
    requirements: { label: string; value: string }[]; assumptions: string[];
};
export type BuildResult = {
    workflow_id: number; name: string; languages: string[]; direction: string;
    breakdown: { id: string; title: string; body: string }[];
    still_to_configure: { id: string; label: string; detail: string; href: string }[];
};

export class ArchitectError extends Error {
    constructor(message: string, public code?: string) {
        super(message);
    }
}

type Fetcher = (url: string, init: RequestInit) => Promise<Response>;

export async function architectRequest<T>(
    baseUrl: string, path: string, token: string, body: unknown, fetcher: Fetcher = fetch,
): Promise<T> {
    const res = await fetcher(`${baseUrl}/api/v1/architect${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify(body),
    });
    if (res.ok) return (await res.json()) as T;
    const code = res.headers.get('X-ZCloud-Error') ?? undefined;
    if (code === 'billing_required') {
        throw new ArchitectError('Your account needs an active plan before agents can be created. Pay on the Billing page or ask Z Cloud Digitech to activate it.', code);
    }
    let message = 'Something went wrong. Please try again.';
    try {
        const data = await res.json();
        if (typeof data?.detail === 'string') message = data.detail;
        else if (Array.isArray(data?.detail) && data.detail[0]?.msg) message = data.detail[0].msg;
    } catch { /* non-JSON body */ }
    throw new ArchitectError(message, code);
}

export function useArchitectApi() {
    const { getAccessToken } = useAuth();
    const { config } = useAppConfig();
    const baseUrl = resolveBrowserBackendUrl(config?.backendApiEndpoint);
    const call = useCallback(async <T,>(path: string, body: unknown) => {
        const token = await getAccessToken();
        return architectRequest<T>(baseUrl, path, token, body);
    }, [baseUrl, getAccessToken]);
    return {
        questions: (input: ArchitectInput) => call<QuestionsResult>('/questions', input),
        summary: (input: ArchitectInput) => call<SummaryResult>('/summary', input),
        build: (input: ArchitectInput) => call<BuildResult>('/build', input),
    };
}
