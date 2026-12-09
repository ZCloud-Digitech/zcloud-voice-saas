import { describe, expect, it, vi } from 'vitest';

import { ArchitectError, architectRequest } from './api';

const respond = (status: number, body: unknown, headers: Record<string, string> = {}) =>
    vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status, headers }));

describe('architectRequest', () => {
    it('posts JSON with the bearer token to the architect endpoint', async () => {
        const fetcher = respond(200, { ok: true });
        await expect(architectRequest('https://api.test', '/questions', 'tok', { a: 1 }, fetcher)).resolves.toEqual({ ok: true });
        const [url, init] = fetcher.mock.calls[0];
        expect(url).toBe('https://api.test/api/v1/architect/questions');
        expect((init.headers as Record<string, string>).Authorization).toBe('Bearer tok');
        expect(init.body).toBe('{"a":1}');
    });

    it('turns billing_required into a friendly message', async () => {
        const err = (await architectRequest('', '/build', 't', {}, respond(403, { detail: 'x' }, { 'X-ZCloud-Error': 'billing_required' })).catch((e) => e)) as ArchitectError;
        expect(err).toBeInstanceOf(ArchitectError);
        expect(err.code).toBe('billing_required');
        expect(err.message).toContain('active plan');
    });

    it('surfaces validation detail text', async () => {
        const err = (await architectRequest('', '/questions', 't', {}, respond(422, { detail: 'Choose one of the supported languages' })).catch((e) => e)) as ArchitectError;
        expect(err.message).toBe('Choose one of the supported languages');
    });
});
