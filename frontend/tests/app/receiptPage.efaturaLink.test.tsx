import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AuthProvider } from '@/components/providers/AuthProvider';
import { DEMO_AUTH_KEY } from '@/lib/demoUser';
import { EFATURA_COPY_BUTTON, EFATURA_FIGURES_COPIED, efaturaLinkWarning } from '@/lib/efaturaLink';
import type { Document } from '@/lib/api';
import { getUseParamsMock } from '../navigationState';

const copyEfaturaFigures = vi.fn();

vi.mock('@/lib/api', () => ({
  api: {
    getDocument: vi.fn(),
    getDocumentAuditTrail: vi.fn().mockResolvedValue({ entries: [], total: 0 }),
    updateDocument: vi.fn(),
    deleteDocument: vi.fn(),
    copyEfaturaFigures: (...args: unknown[]) => copyEfaturaFigures(...args),
  },
}));

import { api } from '@/lib/api';
import ReceiptDetailPage from '@/app/receipts/[id]/page';

const SOURCE_KEY = 'atcud:JF8K2M9X-1';

function receipt(overrides: Partial<Document> = {}): Document {
  return {
    id: 'doc-linked',
    user_id: 'user-1',
    status: 'ready',
    storage_key: 'user/recibo.jpg',
    original_filename: 'recibo.jpg',
    mime_type: 'image/jpeg',
    file_size: 1200,
    vendor_name: 'Photo Shop',
    vendor_nif: '500100144',
    invoice_number: 'ft a/123',
    document_type: 'FT',
    suggested_type: null,
    suggested_invoice_number: null,
    at_document_type: null,
    at_invoice_number: null,
    document_date: '2026-01-20',
    net_amount: '80.00',
    vat_amount: '1.00',
    gross_amount: '99.99',
    vat_rate: '23.00',
    ocr_confidence: '90.00',
    field_confidence: null,
    validation_warnings: [],
    review_notes: null,
    expense_category: 'food',
    irs_sector: null,
    deductible_pct: 100,
    deductible_pct_override: null,
    period_tag: '2026-01',
    quarter_tag: '2026-Q1',
    file_url: null,
    thumbnail_url: null,
    created_at: '2026-01-20T12:00:00Z',
    updated_at: '2026-01-20T12:00:00Z',
    ...overrides,
  };
}

const linked = receipt({
  efatura_link: {
    source_key: SOURCE_KEY,
    outcome: 'linked_existing',
    warning: 'Linked to an existing receipt without copying e-Fatura figures.',
    can_copy: true,
    candidate: {
      vendor_name: 'Continente',
      invoice_number: 'FT A/123',
      document_date: '2026-01-20',
      net_amount: '10.00',
      vat_amount: '2.30',
      gross_amount: '12.30',
      vat_rate: '6.00',
    },
  },
});

function renderPage() {
  localStorage.setItem(DEMO_AUTH_KEY, JSON.stringify({ email: 'qa@example.com', id: 'ignored' }));
  return render(
    <AuthProvider>
      <ReceiptDetailPage />
    </AuthProvider>,
  );
}

describe('e-Fatura link on the receipt', () => {
  beforeEach(() => {
    copyEfaturaFigures.mockReset();
    getUseParamsMock().mockReset();
    getUseParamsMock().mockReturnValue({ id: 'doc-linked' });
  });

  afterEach(() => {
    localStorage.removeItem(DEMO_AUTH_KEY);
  });

  it('shows the link warning and source key and keeps the scanned figures', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(linked);
    renderPage();

    expect(await screen.findByText('Photo Shop')).toBeInTheDocument();
    expect(screen.getByText(/N\.º ft a\/123/)).toBeInTheDocument();
    const notice = screen.getByTestId('efatura-link-notice');
    expect(notice).toHaveTextContent(efaturaLinkWarning('linked_existing'));
    expect(notice).not.toHaveTextContent(EFATURA_FIGURES_COPIED);
    expect(notice).toHaveTextContent(SOURCE_KEY);
    expect(notice).not.toHaveTextContent('Continente');
    expect(notice).not.toHaveTextContent('12,30');
    expect(screen.getByRole('button', { name: EFATURA_COPY_BUTTON })).toBeEnabled();
  });

  it('offers no copy when the link is hidden or has no totals', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(
      receipt({
        efatura_link: {
          source_key: 'atcud:HIDDEN-1',
          outcome: 'linked_hidden',
          warning: 'Linked to a hidden receipt without restoring it or copying e-Fatura figures.',
          can_copy: false,
        },
      }),
    );
    renderPage();

    const notice = await screen.findByTestId('efatura-link-notice');
    expect(notice).toHaveTextContent(efaturaLinkWarning('linked_hidden'));
    expect(notice).toHaveTextContent('atcud:HIDDEN-1');
    expect(screen.queryByRole('button', { name: EFATURA_COPY_BUTTON })).not.toBeInTheDocument();
  });

  it('renders a receipt with no link as it does today', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(receipt());
    renderPage();

    expect(await screen.findByText('Photo Shop')).toBeInTheDocument();
    expect(screen.queryByTestId('efatura-link-notice')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: EFATURA_COPY_BUTTON })).not.toBeInTheDocument();
  });

  it('copies the AT figures only after the button is pressed', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(linked);
    copyEfaturaFigures.mockImplementation(async () => {
      vi.mocked(api.getDocument).mockResolvedValue(
        receipt({
          ...linked,
          vendor_name: 'Continente',
          invoice_number: 'FT A/123',
          net_amount: '10.00',
          vat_amount: '2.30',
          gross_amount: '12.30',
          vat_rate: '6.00',
          efatura_link: { ...linked.efatura_link!, figures_copied: true, can_copy: false },
        }),
      );
      return receipt();
    });
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: EFATURA_COPY_BUTTON }));
    expect(copyEfaturaFigures).not.toHaveBeenCalled();
    const noticeBefore = screen.getByTestId('efatura-link-notice');
    expect(noticeBefore).toHaveTextContent('Fornecedor:');
    expect(noticeBefore).toHaveTextContent('Photo Shop → Continente');
    expect(noticeBefore).toHaveTextContent('6%');
    expect(screen.getByText(/6%/)).toBeInTheDocument();
    const confirmList = noticeBefore.querySelector('ul');
    expect(confirmList).not.toBeNull();
    expect(document.activeElement).toBe(confirmList);

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
    expect(copyEfaturaFigures).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(screen.getByRole('button', { name: EFATURA_COPY_BUTTON }));

    fireEvent.click(screen.getByRole('button', { name: EFATURA_COPY_BUTTON }));
    const confirmListAgain = screen.getByTestId('efatura-link-notice').querySelector('ul');
    expect(document.activeElement).toBe(confirmListAgain);
    fireEvent.keyDown(confirmListAgain as HTMLElement, { key: 'Escape' });
    expect(copyEfaturaFigures).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(screen.getByRole('button', { name: EFATURA_COPY_BUTTON }));

    fireEvent.click(screen.getByRole('button', { name: EFATURA_COPY_BUTTON }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar' }));
    expect(copyEfaturaFigures).toHaveBeenCalledTimes(1);
    expect(copyEfaturaFigures).toHaveBeenCalledWith('doc-linked');
    const notice = await screen.findByTestId('efatura-link-notice');
    expect(notice).toHaveTextContent(EFATURA_FIGURES_COPIED);
    expect(notice).not.toHaveTextContent('A importação não copiou');
    expect(screen.queryByRole('button', { name: EFATURA_COPY_BUTTON })).not.toBeInTheDocument();
    await waitFor(() => {
      const status = notice.querySelector('[role="status"]');
      expect(document.activeElement).not.toBe(document.body);
      expect(status).not.toBeNull();
      expect(document.activeElement).toBe(status);
      expect(document.activeElement).toHaveTextContent(EFATURA_FIGURES_COPIED);
    });
    await waitFor(() => expect(screen.getByText(/N\.º FT A\/123/)).toBeInTheDocument());
  });

  it('returns to the import sentence after a later edit, and keeps the copy button', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(
      receipt({
        efatura_link: { ...linked.efatura_link!, figures_copied: false },
      }),
    );
    renderPage();

    const notice = await screen.findByTestId('efatura-link-notice');
    expect(notice).toHaveTextContent('A importação não copiou');
    expect(notice).not.toHaveTextContent(EFATURA_FIGURES_COPIED);
    expect(screen.getByRole('button', { name: EFATURA_COPY_BUTTON })).toBeEnabled();
  });

  it('hides the copy button while the receipt is being edited', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(linked);
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: 'Editar dados' }));
    expect(screen.queryByRole('button', { name: EFATURA_COPY_BUTTON })).not.toBeInTheDocument();
    expect(copyEfaturaFigures).not.toHaveBeenCalled();
  });
});
