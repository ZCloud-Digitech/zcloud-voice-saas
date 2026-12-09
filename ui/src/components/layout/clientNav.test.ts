import { describe, expect, it } from 'vitest';

import { CLIENT_REDIRECTS } from '@/lib/redirects';

import { NAV_SECTIONS } from './navConfig';

describe('client navigation', () => {
    it('has no Models entry for regular clients but keeps the build tools', () => {
        const items = NAV_SECTIONS.flatMap((s) => s.items);
        expect(items.some((i) => i.url.startsWith('/model-configurations') || i.title === 'Models')).toBe(false);
        for (const url of ['/overview', '/workflow', '/telephony-configurations', '/tools']) {
            expect(items.some((i) => i.url === url)).toBe(true);
        }
    });

    it('redirects model configuration pages to the overview', () => {
        expect(CLIENT_REDIRECTS.map((r) => [r.source, r.destination])).toEqual([
            ['/model-configurations', '/overview'],
            ['/model-configurations/:path*', '/overview'],
        ]);
    });
});
