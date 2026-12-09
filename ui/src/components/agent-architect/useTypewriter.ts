'use client';

import { useEffect, useState } from 'react';

/** Cycles through ``examples`` one character at a time. Static when motion is reduced or disabled. */
export function useTypewriter(examples: readonly string[], enabled = true, speedMs = 38, holdMs = 1800): string {
    const [text, setText] = useState('');
    useEffect(() => {
        const reduce = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
        if (!enabled || reduce || examples.length === 0) {
            setText(examples[0] ?? '');
            return;
        }
        let index = 0, chars = 0, deleting = false;
        let timer: ReturnType<typeof setTimeout>;
        const tick = () => {
            const current = examples[index];
            chars += deleting ? -2 : 1;
            chars = Math.max(0, Math.min(chars, current.length));
            setText(current.slice(0, chars));
            let delay = deleting ? speedMs / 2 : speedMs;
            if (!deleting && chars === current.length) { deleting = true; delay = holdMs; }
            else if (deleting && chars === 0) { deleting = false; index = (index + 1) % examples.length; delay = 400; }
            timer = setTimeout(tick, delay);
        };
        timer = setTimeout(tick, speedMs);
        return () => clearTimeout(timer);
    }, [examples, enabled, speedMs, holdMs]);
    return text;
}
