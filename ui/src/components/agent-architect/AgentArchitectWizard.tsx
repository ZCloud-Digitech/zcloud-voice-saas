'use client';

import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { type Answers, ArchitectError, type ArchitectInput, type BuildResult, type Question, type SummaryResult, useArchitectApi } from './api';
import { StepBlueprint, StepConfirm, Stepper, StepPrompt, StepQuestions } from './steps';

export function AgentArchitectWizard() {
    const router = useRouter();
    const api = useArchitectApi();
    const [step, setStep] = useState(1);
    const [prompt, setPrompt] = useState('');
    const [language, setLanguage] = useState('english');
    const [industry, setIndustry] = useState<string | null>(null);
    const [questions, setQuestions] = useState<Question[]>([]);
    const [answers, setAnswers] = useState<Answers>({});
    const [summary, setSummary] = useState<SummaryResult | null>(null);
    const [notes, setNotes] = useState('');
    const [changing, setChanging] = useState(false);
    const [result, setResult] = useState<BuildResult | null>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const input = (): ArchitectInput => ({
        prompt: prompt.trim(), language, industry, answers, revision_notes: notes.trim() || null,
    });

    async function guarded(fn: () => Promise<void>) {
        setBusy(true); setError(null);
        try { await fn(); }
        catch (e) { setError(e instanceof ArchitectError ? e.message : 'Something went wrong. Please try again.'); }
        finally { setBusy(false); }
    }

    return (
        <div className="mx-auto w-full max-w-4xl">
            <Stepper step={step} />
            {error && <p role="alert" className="mb-4 rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
            {step === 1 && <StepPrompt {...{ prompt, setPrompt, language, setLanguage, industry, setIndustry, busy }}
                onNext={() => guarded(async () => {
                    const data = await api.questions(input());
                    setQuestions(data.questions);
                    // keep answers only for questions that still exist
                    setAnswers((prev) => Object.fromEntries(Object.entries(prev).filter(([id]) => data.questions.some((q) => q.id === id))));
                    setStep(2);
                })} />}
            {step === 2 && <StepQuestions {...{ questions, answers, busy }}
                setAnswer={(id, a) => setAnswers((prev) => ({ ...prev, [id]: a }))}
                onBack={() => setStep(1)}
                onNext={() => guarded(async () => { setSummary(await api.summary(input())); setChanging(false); setStep(3); })} />}
            {step === 3 && summary && <StepConfirm {...{ summary, notes, setNotes, changing, setChanging, busy }}
                onEditAnswers={() => setStep(2)}
                onRefresh={() => guarded(async () => { setSummary(await api.summary(input())); setChanging(false); })}
                onApprove={() => guarded(async () => { setResult(await api.build(input())); setStep(4); })} />}
            {step === 4 && result && <StepBlueprint result={result} onOpen={() => router.push(`/workflow/${result.workflow_id}?view=canvas`)} />}
        </div>
    );
}
