"use client";

import { ArrowRight, CreditCard, PhoneCall, Sparkles, Workflow } from 'lucide-react';
import Link from 'next/link';

import { PageLayout } from '@/components/layout/PageLayout';
import { Button } from '@/components/ui/button';
import { SUPPORT_EMAIL } from "@/constants/documentation";
import { useAuth } from '@/lib/auth';

const QUICK_CARDS = [
    { href: '/workflow', icon: Workflow, title: 'Your agents', body: 'Open, edit and manage the agents you have built.' },
    { href: '/usage', icon: PhoneCall, title: 'Calls', body: 'See live and past calls with outcomes and recordings.' },
    { href: '/billing', icon: CreditCard, title: 'Billing & plan', body: 'Check your plan, expiry date and usage.' },
] as const;

export default function OverviewPage() {
    const { user, provider } = useAuth();
    const isOSSMode = provider !== 'stack';
    const firstName = user?.displayName?.split(' ')[0];

    return (
        <PageLayout
            title={isOSSMode || !firstName ? "Welcome to Z Cloud Voice" : `Welcome, ${firstName}`}
            description="Your 24/7 AI Call Agent, ready in a few guided steps.">
            <Link href="/workflow/create" aria-label="Create a new 24/7 AI Call Agent"
                className="group block rounded-2xl border bg-gradient-to-br from-primary/10 via-background to-background p-8 transition hover:border-primary/60 hover:shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-6">
                    <div className="max-w-xl space-y-2">
                        <span className="inline-flex items-center gap-2 text-sm font-medium text-primary"><Sparkles className="h-4 w-4" />Guided setup</span>
                        <h2 className="text-2xl font-semibold">Create a new 24/7 AI Call Agent</h2>
                        <p className="text-muted-foreground">Describe your business, pick a language, answer four quick questions, and we build the agent for you.</p>
                    </div>
                    <span className="inline-flex items-center gap-2 rounded-full bg-primary px-5 py-2.5 text-sm font-medium text-primary-foreground">
                        Start <ArrowRight className="h-4 w-4 transition group-hover:translate-x-0.5" />
                    </span>
                </div>
            </Link>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                {QUICK_CARDS.map(({ href, icon: Icon, title, body }) => (
                    <Link key={href} href={href} className="rounded-xl border p-5 transition hover:border-primary/60 hover:bg-muted/40">
                        <Icon className="mb-3 h-5 w-5 text-muted-foreground" />
                        <h3 className="font-medium">{title}</h3>
                        <p className="mt-1 text-sm text-muted-foreground">{body}</p>
                    </Link>
                ))}
            </div>

            <p className="text-sm text-muted-foreground">
                Need a hand?{' '}
                <Button asChild variant="link" className="h-auto p-0"><a href={`mailto:${SUPPORT_EMAIL}`}>Contact Z Cloud Digitech support</a></Button>
                {' '}or <Link href="/request-demo" className="underline underline-offset-4">book a demo</Link>.
            </p>
        </PageLayout>
    );
}
