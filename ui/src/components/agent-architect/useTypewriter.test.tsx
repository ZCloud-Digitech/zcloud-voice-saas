import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useTypewriter } from './useTypewriter';

const EXAMPLES = ['Hello there', 'Second one'];

describe('useTypewriter', () => {
    beforeEach(() => { vi.useFakeTimers(); });
    afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

    it('types characters progressively then moves to the next example', () => {
        vi.stubGlobal('matchMedia', () => ({ matches: false }));
        const { result } = renderHook(() => useTypewriter(EXAMPLES, true, 10, 50));
        expect(result.current).toBe('');
        act(() => { vi.advanceTimersByTime(55); });
        expect(result.current.length).toBeGreaterThan(0);
        expect('Hello there'.startsWith(result.current)).toBe(true);
        act(() => { vi.advanceTimersByTime(2000); });
        expect(EXAMPLES.some((e) => e.startsWith(result.current))).toBe(true);
    });

    it('is static for reduced motion and when disabled', () => {
        vi.stubGlobal('matchMedia', () => ({ matches: true }));
        expect(renderHook(() => useTypewriter(EXAMPLES, true)).result.current).toBe('Hello there');
        vi.stubGlobal('matchMedia', () => ({ matches: false }));
        expect(renderHook(() => useTypewriter(EXAMPLES, false)).result.current).toBe('Hello there');
    });
});
