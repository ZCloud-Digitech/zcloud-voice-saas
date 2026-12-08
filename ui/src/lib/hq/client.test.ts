import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { HqApiError, hqRequest, hqSession } from './client';

describe('hq client', () => {
    beforeEach(() => hqSession.clear());
    afterEach(() => vi.unstubAllGlobals());

    it('sends the bearer token and parses JSON', async () => {
        hqSession.save('tok', { email: 'a@b.c', role: 'SUPER_ADMIN', permissions: ['clients:read'] });
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: 1 }), { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);
        expect(await hqRequest('http://api', '/hq/summary')).toEqual({ ok: 1 });
        const [url, init] = fetchMock.mock.calls[0];
        expect(url).toBe('http://api/api/v1/hq/summary');
        expect((init.headers as Record<string, string>).Authorization).toBe('Bearer tok');
        expect(hqSession.can('clients:read')).toBe(true);
        expect(hqSession.can('partners:manage')).toBe(false);
    });

    it('omits the token for public calls and surfaces API errors', async () => {
        hqSession.save('tok', { email: 'a@b.c', role: 'SUPER_ADMIN', permissions: [] });
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'Nope' }), { status: 404 }));
        vi.stubGlobal('fetch', fetchMock);
        await expect(hqRequest('http://api', '/public/x', { auth: false })).rejects.toMatchObject({ status: 404, message: 'Nope' });
        expect((fetchMock.mock.calls[0][1].headers as Record<string, string>).Authorization).toBeUndefined();
        await expect(hqRequest('http://api', '/public/x')).rejects.toBeInstanceOf(HqApiError);
    });

    it('clears the session', () => {
        hqSession.save('tok', { email: 'a@b.c', role: 'X', permissions: [] });
        hqSession.clear();
        expect(hqSession.token()).toBeNull();
    });
});
