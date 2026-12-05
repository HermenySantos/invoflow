import { render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AccountDeletedNotice, ACCOUNT_DELETED_TEXT } from '@/app/AccountDeletedNotice';

const replace = vi.fn();
const search = vi.hoisted(() => ({ value: 'conta=eliminada' }));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace }),
  usePathname: () => '/',
  useSearchParams: () => new URLSearchParams(search.value),
}));

describe('account deleted notice', () => {
  it('mounts an empty status region before there is anything to say', () => {
    search.value = '';
    sessionStorage.clear();
    render(<AccountDeletedNotice />);
    const status = screen.getByRole('status');
    expect(status).toBeInTheDocument();
    expect(status).toHaveTextContent('');
  });

  it('says the account was deleted and drops the query', async () => {
    search.value = 'conta=eliminada';
    sessionStorage.setItem('invoflow-conta-eliminada', '1');
    render(<AccountDeletedNotice />);
    expect(screen.getByRole('status')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('');
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(ACCOUNT_DELETED_TEXT));
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/'));
  });

  it('does not announce a deletion from the query alone', async () => {
    search.value = 'conta=eliminada';
    sessionStorage.clear();
    render(<AccountDeletedNotice />);
    expect(screen.getByRole('status')).toHaveTextContent('');
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/'));
    expect(screen.getByRole('status')).toHaveTextContent('');
  });

  it('still shows the banner after the query is gone', async () => {
    search.value = '';
    sessionStorage.setItem('invoflow-conta-eliminada', '1');
    render(<AccountDeletedNotice />);
    expect(screen.getByRole('status')).toHaveTextContent('');
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(ACCOUNT_DELETED_TEXT));
    expect(sessionStorage.getItem('invoflow-conta-eliminada')).toBeNull();
  });
});