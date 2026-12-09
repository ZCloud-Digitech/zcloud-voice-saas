import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

const api = { questions: vi.fn(), summary: vi.fn(), build: vi.fn() };
vi.mock('./api', async (orig) => ({ ...(await orig<typeof import('./api')>()), useArchitectApi: () => api }));

import { AgentArchitectWizard } from './AgentArchitectWizard';

const QUESTIONS = [
    { id: 'direction', text: 'Should the Tamil agent receive calls, place calls, or both?', allow_custom: true, options: [
        { id: 'inbound', label: 'Inbound Calls', description: 'Answers incoming customer calls 24/7, handles FAQs, and books appointments.' },
        { id: 'outbound', label: 'Outbound Calls', description: 'Dials leads or customers automatically for reminders, follow-ups, and campaigns.' },
        { id: 'both', label: 'Both (Inbound & Outbound)', description: 'Full two-way call handling for reception and automated outreach.' },
    ] },
    ...['goal', 'escalation', 'tone'].map((id) => ({ id, text: `Question ${id}?`, allow_custom: true, options: [
        { id: `${id}-a`, label: `${id} A`, description: `${id} first option` },
        { id: `${id}-b`, label: `${id} B`, description: `${id} second option` },
        { id: `${id}-c`, label: `${id} C`, description: `${id} third option` },
    ] })),
];
const SUMMARY = { domain: 'clinic', language: 'tamil', direction: 'inbound',
    requirements: [{ label: 'Business type', value: 'Clinic / Hospital' }], assumptions: ['Business hours come from your settings.'] };
const BUILT = { workflow_id: 77, name: 'Asha · Clinic (Inbound)', languages: ['Tamil', 'Thanglish', 'English'], direction: 'inbound',
    breakdown: ['Greeting', 'Discovery & Qualification', 'Consultation / Booking', 'Callbacks & Escalation', 'Detected Languages'].map((title, i) => ({ id: `b${i}`, title, body: `${title} body` })),
    still_to_configure: [{ id: 'phone', label: 'Connect a phone number', detail: 'Attach a number', href: '/telephony-configurations' }] };

async function reachQuestions() {
    render(<AgentArchitectWizard />);
    fireEvent.change(screen.getByLabelText('Describe your agent'), { target: { value: 'A clinic receptionist for Chennai patients' } });
    fireEvent.click(screen.getByRole('radio', { name: 'Tamil' }));
    fireEvent.click(screen.getByText('Continue'));
    await screen.findByText('Four quick questions');
}

function answerAll() {
    fireEvent.click(screen.getByRole('radio', { name: /Inbound Calls/ }));
    for (const id of ['goal', 'escalation', 'tone']) fireEvent.click(screen.getByRole('radio', { name: new RegExp(`${id} A`) }));
}

describe('Agent Architect wizard', () => {
    beforeEach(() => {
        Object.values(api).forEach((f) => f.mockReset());
        api.questions.mockResolvedValue({ domain: 'clinic', domain_label: 'Clinic', language: 'tamil', questions: QUESTIONS });
        api.summary.mockResolvedValue(SUMMARY);
        api.build.mockResolvedValue(BUILT);
        push.mockReset();
    });
    afterEach(cleanup);

    it('step 1 offers all eight languages and industry chips, and fills the prompt from a chip', () => {
        render(<AgentArchitectWizard />);
        for (const l of ['Tamil', 'Thanglish', 'English', 'Hindi', 'Malayalam', 'Telugu', 'Kannada', 'Marathi']) {
            expect(screen.getByRole('radio', { name: l })).toBeTruthy();
        }
        expect((screen.getByText('Continue').closest('button') as HTMLButtonElement).disabled).toBe(true);
        fireEvent.click(screen.getByRole('button', { name: 'Clinic / Hospital' }));
        expect((screen.getByLabelText('Describe your agent') as HTMLTextAreaElement).value).toContain('clinic receptionist');
        expect((screen.getByText('Continue').closest('button') as HTMLButtonElement).disabled).toBe(false);
    });

    it('step 2 shows four questions with option descriptions and a custom answer on each', async () => {
        await reachQuestions();
        expect(api.questions).toHaveBeenCalledWith(expect.objectContaining({ language: 'tamil' }));
        expect(screen.getByText(/receive calls, place calls, or both/)).toBeTruthy();
        expect(screen.getByText('Dials leads or customers automatically for reminders, follow-ups, and campaigns.')).toBeTruthy();
        expect(screen.getAllByRole('radio', { name: 'Write my own answer' })).toHaveLength(4);
        expect((screen.getByText('Review requirements').closest('button') as HTMLButtonElement).disabled).toBe(true);
    });

    it('requires a real custom answer before continuing', async () => {
        await reachQuestions();
        answerAll();
        fireEvent.click(screen.getAllByRole('radio', { name: 'Write my own answer' })[1]);
        const next = screen.getByText('Review requirements').closest('button') as HTMLButtonElement;
        expect(next.disabled).toBe(true);
        fireEvent.change(screen.getByLabelText(/Your own answer: Question goal/), { target: { value: 'Only dental enquiries' } });
        expect(next.disabled).toBe(false);
        fireEvent.click(next);
        await screen.findByText('Agent requirements');
        expect(api.summary.mock.calls[0][0].answers.goal).toEqual({ option_id: 'custom', custom: 'Only dental enquiries' });
    });

    it('runs the full flow: confirm gate, build, blueprint, then opens the canvas', async () => {
        await reachQuestions();
        answerAll();
        fireEvent.click(screen.getByText('Review requirements'));
        await screen.findByText('Assumptions to confirm');
        expect(screen.getByText('Business hours come from your settings.')).toBeTruthy();
        expect(api.build).not.toHaveBeenCalled();
        fireEvent.click(screen.getByText('Approve & Build Agent'));
        await screen.findByText('What Your Agent Will Do');
        for (const t of ['Greeting', 'Discovery & Qualification', 'Consultation / Booking', 'Callbacks & Escalation', 'Detected Languages']) {
            expect(screen.getByText(t)).toBeTruthy();
        }
        expect(screen.getByText('Still to Configure')).toBeTruthy();
        expect(screen.getByText('Connect a phone number').getAttribute('href')).toBe('/telephony-configurations');
        fireEvent.click(screen.getByText('Open Agent Studio'));
        expect(push).toHaveBeenCalledWith('/workflow/77?view=canvas');
    });

    it('Request Changes lets the user send revision notes and refreshes the summary', async () => {
        await reachQuestions();
        answerAll();
        fireEvent.click(screen.getByText('Review requirements'));
        await screen.findByText('Agent requirements');
        fireEvent.click(screen.getByText('Request Changes'));
        expect((screen.getByText('Update requirements').closest('button') as HTMLButtonElement).disabled).toBe(true);
        fireEvent.change(screen.getByLabelText('What should change?'), { target: { value: 'Always ask the patient age' } });
        fireEvent.click(screen.getByText('Update requirements'));
        await waitFor(() => expect(api.summary).toHaveBeenCalledTimes(2));
        expect(api.summary.mock.calls[1][0].revision_notes).toBe('Always ask the patient age');
    });

    it('shows the billing message and stays on the confirm step when the account is unpaid', async () => {
        const { ArchitectError } = await import('./api');
        api.build.mockRejectedValue(new ArchitectError('Your account needs an active plan before agents can be created.', 'billing_required'));
        await reachQuestions();
        answerAll();
        fireEvent.click(screen.getByText('Review requirements'));
        await screen.findByText('Agent requirements');
        fireEvent.click(screen.getByText('Approve & Build Agent'));
        expect((await screen.findByRole('alert')).textContent).toContain('active plan');
        expect(screen.getByText('Approve & Build Agent')).toBeTruthy();
    });
});
