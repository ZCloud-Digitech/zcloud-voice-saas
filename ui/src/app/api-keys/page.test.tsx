import { render } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import APIKeysPage from './page';

const replace = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({ useRouter: () => ({ replace }) }));

beforeEach(() => replace.mockClear());

describe('API keys page', () => {
    it('renders nothing and sends the user to the overview', () => {
        const { container } = render(<APIKeysPage />);
        expect(container.innerHTML).toBe('');
        expect(replace).toHaveBeenCalledWith('/overview');
    });
});
