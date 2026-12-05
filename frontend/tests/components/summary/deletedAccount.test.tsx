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
    const alert = await screen.findByRole('alert');
    expect(screen.getAllByRole('alert')).toHaveLength(1);
    expect(alert).toHaveTextContent(ACCOUNT_DELETED_TEXT);
    expect(document.getElementById('summary-deleted-message')).toHaveTextContent(ACCOUNT_DELETED_TEXT);
    expect(screen.getByRole('button', { name: 'Terminar sessão' })).toHaveAttribute('aria-describedby', 'summary-deleted-message');
    expect(screen.getByRole('button', { name: 'Terminar sessão' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tentar novamente' })).not.toBeInTheDocument();
  });

  it('shows one alert when the summary cannot be loaded', async () => {
    vi.mocked(api.getSummary).mockRejectedValue(new Error('nope'));
    vi.mocked(api.getDocuments).mockResolvedValue({
      documents: [],
      total: 1,
      page: 1,
      page_size: 1,
      has_more: false,
    });
    render(
      <AuthProvider>
        <SummaryPage />
      </AuthProvider>,
    );
    const alert = await screen.findByRole('alert');
    expect(screen.getAllByRole('alert')).toHaveLength(1);
    expect(alert.textContent?.replace('Tentar novamente', '')).toMatch(/Não foi possível carregar o resumo\.$/);
  });
});
