import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { DocLink } from './DocLink';

describe('DocLink', () => {
    it('renders nothing when no docs URL is configured', () => {
        const { container } = render(<DocLink href="">Learn more</DocLink>);
        expect(container.innerHTML).toBe('');
    });

    it('renders a safe external link when a URL is given', () => {
        render(<DocLink href="https://docs.example.test/a">Learn more</DocLink>);
        const link = screen.getByRole('link', { name: 'Learn more' });
        expect(link.getAttribute('href')).toBe('https://docs.example.test/a');
        expect(link.getAttribute('rel')).toBe('noopener noreferrer');
        expect(link.getAttribute('target')).toBe('_blank');
    });
});
