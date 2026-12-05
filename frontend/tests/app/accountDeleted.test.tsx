import { render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AccountDeletedNotice, ACCOUNT_DELETED_TEXT } from '@/app/AccountDeletedNotice';

const replace = vi.fn();

vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace }),
  usePathname: () => '/',
  useSearchParams: () => new URLSearchParams('conta=eliminada'),
}));

describe('account deleted notice', () => {
  it('says the account was deleted and drops the query', async () => {
    render(<AccountDeletedNotice />);
    expect(await screen.findByRole('status')).toHaveTextContent(ACCOUNT_DELETED_TEXT);
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/'));
  });
});