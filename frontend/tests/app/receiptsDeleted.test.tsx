import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '@/components/providers/AuthProvider';
import { DEMO_AUTH_KEY } from '@/lib/demoUser';
import { ACCOUNT_DELETED_TEXT } from '@/app/AccountDeletedNotice';
import { hardNavigate } from '@/lib/navigate';

vi.mock('@/lib/api', () => ({
  api: { getDocuments: vi.fn() },
}));

vi.mock('@/lib/navigate', () => ({ hardNavigate: vi.fn() }));

import { api } from '@/lib/api';
import ReceiptsPage from '@/app/receipts/page';

describe('receipts list when the account is gone', () => {
  beforeEach(() => {
    vi.mocked(hardNavigate).mockReset();
    localStorage.setItem(DEMO_AUTH_KEY, JSON.stringify({ email: 'qa@example.com', id: 'ignored' }));
    vi.mocked(api.getDocuments).mockRejectedValue({ status: 410, message: 'gone' });
  });

  it('says the account was deleted and offers to end the session', async () => {
    render(
      <AuthProvider>
        <ReceiptsPage />
      </AuthProvider>,
    );
    const alert = await screen.findByRole('alert');
    expect(screen.getAllByRole('alert')).toHaveLength(1);
    expect(alert).toHaveTextContent(ACCOUNT_DELETED_TEXT);
    expect(document.getElementById('receipts-deleted-message')).toHaveTextContent(ACCOUNT_DELETED_TEXT);
    expect(screen.getByRole('button', { name: 'Terminar sessão' })).toHaveAttribute('aria-describedby', 'receipts-deleted-message');
    expect(screen.queryByRole('button', { name: 'Tentar de novo' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tentar carregar de novo' })).not.toBeInTheDocument();
    screen.getByRole('button', { name: 'Terminar sessão' }).click();
    expect(hardNavigate).toHaveBeenCalledWith('/');
  });
});
