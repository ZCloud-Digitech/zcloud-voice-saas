import { afterEach, describe, expect, it, vi } from 'vitest';

import { resolveBrowserBackendUrl, resolveBrowserWebSocketUrl } from './apiClient';

describe('browser backend URLs', () => {
    afterEach(() => {
        vi.unstubAllEnvs();
        vi.unstubAllGlobals();
    });

    it('keeps HTTP same-origin even when a backend URL is configured', () => {
        vi.stubGlobal('window', { location: { origin: 'https://app.example.com' } });
        vi.stubEnv('NEXT_PUBLIC_BACKEND_URL', 'https://api.example.com');
        expect(resolveBrowserBackendUrl()).toBe('https://app.example.com');
    });

    it('converts the backend endpoint to wss for sockets', () => {
        vi.stubEnv('NEXT_PUBLIC_WS_BACKEND_URL', '');
        vi.stubEnv('NEXT_PUBLIC_BACKEND_URL', '');
        expect(resolveBrowserWebSocketUrl('https://api.example.com/')).toBe('wss://api.example.com');
    });

    it('prefers NEXT_PUBLIC_WS_BACKEND_URL', () => {
        vi.stubEnv('NEXT_PUBLIC_WS_BACKEND_URL', 'wss://ws.example.com');
        expect(resolveBrowserWebSocketUrl('https://api.example.com')).toBe('wss://ws.example.com');
    });
});
