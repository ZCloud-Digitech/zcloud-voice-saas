"use client";

import Link from 'next/link';

import { PageLayout } from '@/components/layout/PageLayout';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { SUPPORT_EMAIL } from "@/constants/documentation";
import { useAuth } from '@/lib/auth';

export default function OverviewPage() {
    const { user, provider } = useAuth();
    const isOSSMode = provider !== 'stack';

    return (
        <PageLayout
            title={isOSSMode ? "Welcome to Z Cloud Voice" : `Welcome${user?.displayName ? `, ${user.displayName.split(' ')[0]}` : ''}!`}
            description="Manage your 24/7 AI Call Agents, voice workflows, and live customer calls.">
            {/* Quick Actions */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <Card>
                    <CardHeader>
                        <CardTitle>Create and Manage your Voice Agents</CardTitle>
                        <CardDescription>
                            Build powerful AI Voice Agents with our visual editor
                        </CardDescription>
                    </CardHeader>
                    <CardContent>
                        <Button asChild>
                            <Link href="/workflow">
                                Go to Agents
                            </Link>
                        </Button>
                    </CardContent>
                </Card>

                <Card>
                    <CardHeader>
                        <CardTitle>Configure Services</CardTitle>
                        <CardDescription>
                            Set up your AI services like LLM, TTS, and STT providers
                        </CardDescription>
                    </CardHeader>
                    <CardContent>
                        <Button asChild variant="outline">
                            <Link href="/model-configurations">
                                Configure Models
                            </Link>
                        </Button>
                    </CardContent>
                </Card>
            </div>

            {/* Z Cloud Support & Quick Actions */}
            <Card>
                <CardHeader>
                    <CardTitle>Z Cloud Support &amp; Quick Actions</CardTitle>
                    <CardDescription>
                        Monitor live calls, manage your subscription, or reach ZCloud Digitech support
                    </CardDescription>
                </CardHeader>
                <CardContent>
                    <div className="flex flex-wrap gap-4">
                        <Button asChild variant="outline">
                            <Link href="/usage">View Live Calls</Link>
                        </Button>
                        <Button asChild variant="outline">
                            <Link href="/billing">Billing &amp; Plan</Link>
                        </Button>
                        <Button asChild variant="outline">
                            <Link href="/request-demo">Book a Demo / Support</Link>
                        </Button>
                        <Button asChild variant="outline">
                            <a href={`mailto:${SUPPORT_EMAIL}`}>Contact Support</a>
                        </Button>
                    </div>
                </CardContent>
            </Card>
        </PageLayout>
    );
}
