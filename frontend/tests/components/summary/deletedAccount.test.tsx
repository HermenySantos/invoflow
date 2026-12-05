import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SummaryPage from '@/app/summary/page';
import { AuthProvider } from '@/components/providers/AuthProvider';
import { DEMO_AUTH_KEY } from '@/lib/demoUser';
import { api } from '@/lib/api';
import { ACCOUNT_DELETED_TEXT } from '@/app/AccountDeletedNotice';

vi.mock('@clerk/nextjs', () => ({
  useUser: () => ({ user: null, isLoaded: true, isSignedIn: false }),
  useClerk: () => ({ signOut: vi.fn() }),
}));

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    api: {
      getSummary: vi.fn(),
      getDocuments: vi.fn(),
      downloadExport: vi.fn(),
      upsertVatSales: vi.fn(),
    },
  };
});

describe('summary when the account is gone', () => {
  beforeEach(() => {
    localStorage.setItem(DEMO_AUTH_KEY, JSON.stringify({ id: 'demo', email: 'ana@empresa.pt' }));
    vi.mocked(api.getSummary).mockRejectedValue({ status: 410, message: 'gone' });
    vi.mocked(api.getDocuments).mockRejectedValue({ status: 410, message: 'gone' });
  });

  it('says the account was deleted and offers to end the session', async () => {
    render(
      <AuthProvider>
        <SummaryPage />
      </AuthProvider>,
    );
    expect(await screen.findByText(ACCOUNT_DELETED_TEXT)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Terminar sessão' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tentar novamente' })).not.toBeInTheDocument();
  });
});
