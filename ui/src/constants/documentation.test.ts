import { describe, expect, it } from 'vitest';

import { DOCS_BASE, docsUrl, NODE_DOCUMENTATION_URLS, SUPPORT_EMAIL } from './documentation';

describe('documentation links are opt-in', () => {
    it('yields no external URL unless NEXT_PUBLIC_DOCS_URL is set', () => {
        expect(DOCS_BASE).toBe('');
        expect(docsUrl('/voice-agent/agent')).toBe('');
        expect(Object.values(NODE_DOCUMENTATION_URLS).every((url) => url === '')).toBe(true);
    });

    it('points support at Z Cloud Digitech', () => {
        expect(SUPPORT_EMAIL).toBe('zclouddigitech@gmail.com');
    });
});
