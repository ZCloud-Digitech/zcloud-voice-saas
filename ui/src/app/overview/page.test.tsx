import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { displayName: 'Meena Raj' }, provider: 'stack' }) }));
vi.mock('@/components/layout/PageLayout', () => ({
    PageLayout: ({ title, children }: { title: React.ReactNode; children: React.ReactNode }) => <div><h1>{title}</h1>{children}</div>,
}));

import OverviewPage from './page';

describe('overview', () => {
    it('is a minimal launchpad: create-agent hero plus agents, calls and billing cards, no model setup', () => {
        render(<OverviewPage />);
        expect(screen.getByText('Welcome, Meena')).toBeTruthy();
        expect(screen.getByLabelText('Create a new 24/7 AI Call Agent').getAttribute('href')).toBe('/workflow/create');
        expect(screen.getByText('Your agents').closest('a')?.getAttribute('href')).toBe('/workflow');
        expect(screen.getByText('Calls').closest('a')?.getAttribute('href')).toBe('/usage');
        expect(screen.getByText('Billing & plan').closest('a')?.getAttribute('href')).toBe('/billing');
        expect(document.body.innerHTML).not.toContain('model-configurations');
    });
});
