'use client';

import { ArrowRight, Check, Loader2 } from 'lucide-react';
import Link from 'next/link';
import { useId } from 'react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { cn } from '@/lib/utils';

import type { Answers, BuildResult, Question, SummaryResult } from './api';
import { EXAMPLE_PROMPTS, INDUSTRY_CHIPS, LANGUAGES, STEPS } from './constants';
import { useTypewriter } from './useTypewriter';

export const CUSTOM_OPTION = 'custom';

export function Stepper({ step }: { step: number }) {
    return (
        <ol className="mb-8 flex items-center gap-2 text-sm" aria-label="Progress">
            {STEPS.map((label, i) => {
                const n = i + 1;
                const state = n < step ? 'done' : n === step ? 'current' : 'todo';
                return (
                    <li key={label} aria-current={state === 'current' ? 'step' : undefined} className="flex items-center gap-2">
                        <span className={cn('flex h-6 w-6 items-center justify-center rounded-full border text-xs',
                            state === 'done' && 'border-primary bg-primary text-primary-foreground',
                            state === 'current' && 'border-primary text-primary',
                            state === 'todo' && 'text-muted-foreground')}>
                            {state === 'done' ? <Check className="h-3 w-3" /> : n}
                        </span>
                        <span className={cn(state === 'todo' && 'text-muted-foreground', 'hidden sm:inline')}>{label}</span>
                        {n < STEPS.length && <span className="mx-1 h-px w-6 bg-border" />}
                    </li>
                );
            })}
        </ol>
    );
}

function Busy({ busy, children }: { busy: boolean; children: React.ReactNode }) {
    return <>{busy && <Loader2 className="h-4 w-4 animate-spin" />}{children}</>;
}

export function StepPrompt(props: {
    prompt: string; setPrompt: (v: string) => void; language: string; setLanguage: (v: string) => void;
    industry: string | null; setIndustry: (v: string | null) => void; busy: boolean; onNext: () => void;
}) {
    const { prompt, setPrompt, language, setLanguage, industry, setIndustry, busy, onNext } = props;
    const placeholder = useTypewriter(EXAMPLE_PROMPTS, prompt.length === 0);
    const ready = prompt.trim().length >= 10 && !!language;
    return (
        <section className="space-y-6">
            <div className="space-y-2">
                <h2 className="text-2xl font-semibold">What should your agent do?</h2>
                <p className="text-muted-foreground">Describe your business and what callers need. A sentence or two is enough.</p>
            </div>
            <Textarea aria-label="Describe your agent" value={prompt} onChange={(e) => setPrompt(e.target.value)}
                placeholder={placeholder} rows={4} maxLength={600} className="text-base" />
            <div className="flex flex-wrap gap-2" role="group" aria-label="Industry quick picks">
                {INDUSTRY_CHIPS.map((chip) => (
                    <button key={chip.id} type="button" aria-pressed={industry === chip.id}
                        onClick={() => { setIndustry(chip.id); setPrompt(chip.prompt); }}
                        className={cn('rounded-full border px-3 py-1.5 text-sm transition',
                            industry === chip.id ? 'border-primary bg-primary/10 text-primary' : 'hover:bg-muted')}>
                        {chip.label}
                    </button>
                ))}
            </div>
            <div className="space-y-2">
                <p className="text-sm font-medium" id="lang-label">Main language</p>
                <div role="radiogroup" aria-labelledby="lang-label" className="flex flex-wrap gap-2">
                    {LANGUAGES.map((l) => (
                        <button key={l.id} type="button" role="radio" aria-checked={language === l.id}
                            onClick={() => setLanguage(l.id)}
                            className={cn('rounded-lg border px-3 py-2 text-sm transition',
                                language === l.id ? 'border-primary bg-primary/10 font-medium text-primary' : 'hover:bg-muted')}>
                            {l.label}
                        </button>
                    ))}
                </div>
            </div>
            <div className="flex items-center justify-between gap-3">
                <Link href="/workflow/create/advanced" className="text-sm text-muted-foreground underline underline-offset-4">Prefer to chat with the builder?</Link>
                <Button disabled={!ready || busy} onClick={onNext}><Busy busy={busy}>Continue<ArrowRight className="h-4 w-4" /></Busy></Button>
            </div>
        </section>
    );
}

function QuestionBlock({ question, index, answer, onChange }: {
    question: Question; index: number; answer: Answers[string] | undefined;
    onChange: (a: Answers[string]) => void;
}) {
    const labelId = useId();
    const selected = answer?.option_id;
    return (
        <fieldset className="space-y-3">
            <legend id={labelId} className="text-base font-medium"><span className="mr-2 text-muted-foreground">{index + 1}.</span>{question.text}</legend>
            <div role="radiogroup" aria-labelledby={labelId} className="grid gap-2 md:grid-cols-3">
                {question.options.map((o) => (
                    <button key={o.id} type="button" role="radio" aria-checked={selected === o.id}
                        onClick={() => onChange({ option_id: o.id })}
                        className={cn('rounded-xl border p-4 text-left transition',
                            selected === o.id ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'hover:bg-muted/50')}>
                        <span className="block font-medium">{o.label}</span>
                        <span className="mt-1 block text-sm text-muted-foreground">{o.description}</span>
                    </button>
                ))}
            </div>
            {question.allow_custom && (
                <div className="space-y-2">
                    <button type="button" role="radio" aria-checked={selected === CUSTOM_OPTION}
                        onClick={() => onChange({ option_id: CUSTOM_OPTION, custom: answer?.custom ?? '' })}
                        className={cn('rounded-lg border px-3 py-2 text-sm transition',
                            selected === CUSTOM_OPTION ? 'border-primary bg-primary/5 font-medium' : 'hover:bg-muted/50')}>
                        Write my own answer
                    </button>
                    {selected === CUSTOM_OPTION && (
                        <Input aria-label={`Your own answer: ${question.text}`} autoFocus maxLength={300} value={answer?.custom ?? ''}
                            onChange={(e) => onChange({ option_id: CUSTOM_OPTION, custom: e.target.value })}
                            placeholder="Type your answer in your own words" />
                    )}
                </div>
            )}
        </fieldset>
    );
}

export function answered(q: Question, a: Answers[string] | undefined): boolean {
    if (!a?.option_id) return false;
    if (a.option_id === CUSTOM_OPTION) return (a.custom ?? '').trim().length >= 3;
    return q.options.some((o) => o.id === a.option_id);
}

export function StepQuestions({ questions, answers, setAnswer, busy, onBack, onNext }: {
    questions: Question[]; answers: Answers; setAnswer: (id: string, a: Answers[string]) => void;
    busy: boolean; onBack: () => void; onNext: () => void;
}) {
    const done = questions.every((q) => answered(q, answers[q.id]));
    return (
        <section className="space-y-8">
            <div className="space-y-2">
                <h2 className="text-2xl font-semibold">Four quick questions</h2>
                <p className="text-muted-foreground">Pick an option, or write your own. This shapes how your agent behaves.</p>
            </div>
            {questions.map((q, i) => <QuestionBlock key={q.id} question={q} index={i} answer={answers[q.id]} onChange={(a) => setAnswer(q.id, a)} />)}
            <div className="flex justify-between gap-3">
                <Button variant="ghost" onClick={onBack}>Back</Button>
                <Button disabled={!done || busy} onClick={onNext}><Busy busy={busy}>Review requirements<ArrowRight className="h-4 w-4" /></Busy></Button>
            </div>
        </section>
    );
}

export function StepConfirm({ summary, notes, setNotes, changing, setChanging, busy, onApprove, onEditAnswers, onRefresh }: {
    summary: SummaryResult; notes: string; setNotes: (v: string) => void; changing: boolean;
    setChanging: (v: boolean) => void; busy: boolean; onApprove: () => void; onEditAnswers: () => void; onRefresh: () => void;
}) {
    return (
        <section className="space-y-6">
            <div className="space-y-2">
                <h2 className="text-2xl font-semibold">Agent requirements</h2>
                <p className="text-muted-foreground">Check this is what you want before we build it.</p>
            </div>
            <dl className="divide-y rounded-xl border">
                {summary.requirements.map((r) => (
                    <div key={`${r.label}-${r.value}`} className="grid gap-1 p-4 md:grid-cols-[14rem_1fr]">
                        <dt className="text-sm text-muted-foreground">{r.label}</dt>
                        <dd className="text-sm">{r.value}</dd>
                    </div>
                ))}
            </dl>
            <aside aria-label="Assumptions to confirm" className="rounded-xl border border-amber-300 bg-amber-50 p-5 dark:border-amber-500/40 dark:bg-amber-500/10">
                <h3 className="mb-2 font-medium">Assumptions to confirm</h3>
                <ul className="list-disc space-y-1 pl-5 text-sm">
                    {summary.assumptions.map((a) => <li key={a}>{a}</li>)}
                </ul>
            </aside>
            {changing && (
                <div className="space-y-2">
                    <label htmlFor="revision" className="text-sm font-medium">What should change?</label>
                    <Textarea id="revision" rows={3} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)}
                        placeholder="For example: always ask for the patient's age, and never discuss fees on the call." />
                    <div className="flex flex-wrap gap-2">
                        <Button disabled={busy || notes.trim().length < 3} onClick={onRefresh}>Update requirements</Button>
                        <Button variant="outline" onClick={onEditAnswers}>Edit my answers</Button>
                        <Button variant="ghost" onClick={() => setChanging(false)}>Cancel</Button>
                    </div>
                </div>
            )}
            <div className="flex flex-wrap justify-between gap-3">
                <Button variant="outline" onClick={() => setChanging(true)} disabled={changing}>Request Changes</Button>
                <Button disabled={busy} onClick={onApprove}><Busy busy={busy}>Approve &amp; Build Agent</Busy></Button>
            </div>
        </section>
    );
}

export function StepBlueprint({ result, onOpen }: { result: BuildResult; onOpen: () => void }) {
    return (
        <section className="space-y-6">
            <div className="space-y-2">
                <h2 className="text-2xl font-semibold">{result.name}</h2>
                <p className="text-muted-foreground">Your agent is built. Here is what it will do.</p>
            </div>
            <h3 className="font-medium">What Your Agent Will Do</h3>
            <div className="grid gap-3 md:grid-cols-2">
                {result.breakdown.map((b) => (
                    <div key={b.id} className="rounded-xl border p-4">
                        <h4 className="mb-1 text-sm font-medium">{b.title}</h4>
                        <p className="text-sm text-muted-foreground">{b.body}</p>
                    </div>
                ))}
            </div>
            <div className="rounded-xl border p-5">
                <h3 className="mb-3 font-medium">Still to Configure</h3>
                <ul className="space-y-3">
                    {result.still_to_configure.map((item) => (
                        <li key={item.id} className="flex items-start gap-3 text-sm">
                            <span className="mt-0.5 h-4 w-4 shrink-0 rounded border" aria-hidden />
                            <span><Link href={item.href} className="font-medium underline underline-offset-4">{item.label}</Link>
                                <span className="block text-muted-foreground">{item.detail}</span></span>
                        </li>
                    ))}
                </ul>
            </div>
            <div className="flex justify-end"><Button size="lg" onClick={onOpen}>Open Agent Studio<ArrowRight className="h-4 w-4" /></Button></div>
        </section>
    );
}
