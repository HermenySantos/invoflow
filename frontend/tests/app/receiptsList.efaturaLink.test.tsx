import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { AuthProvider } from '@/components/providers/AuthProvider';
import { DEMO_AUTH_KEY } from '@/lib/demoUser';
import { EFATURA_FIGURES_COPIED, efaturaLinkWarning } from '@/lib/efaturaLink';
import type { Document, DocumentListResponse } from '@/lib/api';

vi.mock('@/lib/api', () => ({
  api: {
    getDocuments: vi.fn(),
  },
}));

import { api } from '@/lib/api';
import ReceiptsPage from '@/app/receipts/page';

function receipt(overrides: Partial<Document> = {}): Document {
  return {
    id: 'doc-plain',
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
    linked_at_pair: null,
    efatura_link: null,
    document_date: '2026-01-20',
    net_amount: '80.00',
    vat_amount: '1.00',
    gross_amount: '99.99',
    vat_rate: '23.00',
    ocr_confidence: null,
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

describe('receipts list e-Fatura link notice', () => {
  beforeEach(() => {
    localStorage.setItem(DEMO_AUTH_KEY, JSON.stringify({ email: 'qa@example.com', id: 'ignored' }));
  });

  afterEach(() => {
    localStorage.removeItem(DEMO_AUTH_KEY);
  });

  it('shows the warning and source key on a linked row and nothing on an unlinked row', async () => {
    const body: DocumentListResponse = {
      documents: [
        receipt({
          id: 'doc-linked',
          vendor_name: 'Photo Shop',
          efatura_link: {
            source_key: 'atcud:JF8K2M9X-1',
            outcome: 'linked_existing',
            warning: 'Linked to an existing receipt without copying e-Fatura figures.',
            can_copy: true,
          },
        }),
        receipt({ id: 'doc-plain', vendor_name: 'Oficina do Bairro', efatura_link: null }),
      ],
      total: 2,
      page: 1,
      page_size: 20,
      has_more: false,
    };
    vi.mocked(api.getDocuments).mockResolvedValue(body);
    render(
      <AuthProvider>
        <ReceiptsPage />
      </AuthProvider>,
    );

    const linked = await screen.findByRole('link', { name: /Photo Shop/ });
    expect(linked).toHaveTextContent('e-Fatura');
    expect(linked).not.toHaveTextContent(efaturaLinkWarning('linked_existing'));
    expect(linked).not.toHaveTextContent(EFATURA_FIGURES_COPIED);
    expect(linked).not.toHaveTextContent('atcud:JF8K2M9X-1');
    expect(linked).toHaveAccessibleName(/, e-Fatura$/);
    expect(linked).toHaveTextContent('Photo Shop');
    expect(linked).not.toHaveTextContent('Continente');

    const plain = screen.getByRole('link', { name: /Oficina do Bairro/ });
    expect(plain).not.toHaveTextContent('atcud:');
    expect(plain).not.toHaveTextContent(efaturaLinkWarning('linked_existing'));
  });

  it('says the figures were copied while they still match, and the import sentence after an edit', async () => {
    const body: DocumentListResponse = {
      documents: [
        receipt({
          id: 'doc-copied',
          vendor_name: 'Padaria Seis',
          efatura_link: {
            source_key: 'atcud:RATE-6',
            outcome: 'linked_existing',
            warning: 'Linked to an existing receipt without copying e-Fatura figures.',
            can_copy: true,
            figures_copied: true,
          },
        }),
        receipt({
          id: 'doc-edited',
          vendor_name: 'Nome corrigido',
          efatura_link: {
            source_key: 'atcud:RATE-6',
            outcome: 'linked_existing',
            warning: 'Linked to an existing receipt without copying e-Fatura figures.',
            can_copy: true,
            figures_copied: false,
          },
        }),
      ],
      total: 2,
      page: 1,
      page_size: 20,
      has_more: false,
    };
    vi.mocked(api.getDocuments).mockResolvedValue(body);
    render(
      <AuthProvider>
        <ReceiptsPage />
      </AuthProvider>,
    );

    const copied = await screen.findByRole('link', { name: /Padaria Seis/ });
    expect(copied).toHaveTextContent(EFATURA_FIGURES_COPIED);
    expect(copied).not.toHaveTextContent('A importação não copiou');
    expect(copied).not.toHaveTextContent('atcud:RATE-6');

    const edited = screen.getByRole('link', { name: /Nome corrigido/ });
    expect(edited).toHaveTextContent('e-Fatura');
    expect(edited).not.toHaveTextContent('A importação não copiou');
    expect(edited).not.toHaveTextContent(EFATURA_FIGURES_COPIED);
  });
});
