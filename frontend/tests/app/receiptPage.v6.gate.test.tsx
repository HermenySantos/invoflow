import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AuthProvider } from '@/components/providers/AuthProvider';
import { SUGGESTED_TYPE_HINT } from '@/lib/reviewEdit';
import { DEMO_AUTH_KEY } from '@/lib/demoUser';
import type { Document } from '@/lib/api';

const updateDocument = vi.fn();

vi.mock('@/lib/api', () => ({
  api: {
    getDocument: vi.fn(),
    getDocumentAuditTrail: vi.fn().mockResolvedValue({ entries: [], total: 0 }),
    updateDocument: (...args: unknown[]) => updateDocument(...args),
    deleteDocument: vi.fn(),
  },
}));

import { api } from '@/lib/api';
import ReceiptDetailPage from '@/app/receipts/[id]/page';

function receipt(overrides: Partial<Document> = {}): Document {
  return {
    id: 'doc-v6',
    user_id: 'user-1',
    status: 'needs_review',
    storage_key: 'user/nota.png',
    original_filename: 'nota.png',
    mime_type: 'image/png',
    file_size: 1200,
    vendor_name: 'Padaria Exemplo Lda',
    vendor_nif: '123456002',
    invoice_number: null,
    document_type: 'unclassified',
    suggested_type: 'FT',
    suggested_invoice_number: 'FT A/12',
    at_document_type: null,
    document_date: '2026-03-31',
    net_amount: '8.13',
    vat_amount: '1.87',
    gross_amount: '10.00',
    vat_rate: '23.00',
    ocr_confidence: '80.00',
    field_confidence: null,
    validation_warnings: [],
    review_notes: null,
    expense_category: 'food',
    irs_sector: null,
    deductible_pct: 100,
    deductible_pct_override: null,
    period_tag: '2026-03',
    quarter_tag: '2026-Q1',
    file_url: null,
    thumbnail_url: null,
    created_at: '2026-03-31T12:00:00Z',
    updated_at: '2026-03-31T12:00:00Z',
    ...overrides,
  };
}

function renderPage() {
  localStorage.setItem(
    DEMO_AUTH_KEY,
    JSON.stringify({ email: 'qa@example.com', id: 'ignored' }),
  );
  return render(
    <AuthProvider>
      <ReceiptDetailPage />
    </AuthProvider>,
  );
}

describe('receipt page gate 6', () => {
  beforeEach(() => {
    updateDocument.mockReset();
    updateDocument.mockResolvedValue(receipt());
    vi.mocked(api.getDocument).mockResolvedValue(receipt());
  });

  it('preselects the suggested type for confirmation and leaves the number empty', async () => {
    renderPage();

    const confirm = await screen.findByRole('button', { name: 'Está correto' });
    const select = screen.getByLabelText(/Tipo de documento/);
    expect(confirm).toBeDisabled();
    expect(select).toHaveValue('unclassified');
    expect(select.querySelectorAll('option')[1]).toHaveTextContent('Fatura (sugerido)');
    expect(confirm).toHaveAccessibleDescription(SUGGESTED_TYPE_HINT);
    expect(document.getElementById('confirm-type-hint')).not.toHaveClass('invisible');
    expect(document.getElementById('confirm-type-hint')).toHaveTextContent(SUGGESTED_TYPE_HINT);
    expect(document.querySelector('#confirm-type-hint .whitespace-nowrap')).toHaveTextContent('Escolha-o');
    expect(screen.queryByRole('button', { name: /Usar sugestão|Usar n/ })).not.toBeInTheDocument();
    expect(screen.getAllByText('Sugestão: Fatura').length).toBeGreaterThan(0);
    expect(screen.getByText('NIF 123 456 002')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Editar dados' }));
    expect(screen.getByLabelText('Tipo de documento')).toHaveValue('unclassified');
    expect(screen.getByLabelText('N.º da fatura')).toHaveValue('');
    expect(screen.queryByRole('button', { name: /Usar/ })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Tipo de documento/), { target: { value: 'NC' } });
    const save = screen.getByRole('button', { name: 'Guardar e confirmar' });
    expect(save).toBeEnabled();
    fireEvent.click(save);

    await waitFor(() => expect(updateDocument).toHaveBeenCalledTimes(1));
    expect(updateDocument).toHaveBeenCalledWith(
      'doc-v6',
      expect.objectContaining({
        document_type: 'NC',
        invoice_number: null,
        status: 'ready',
      }),
    );
    const payload = updateDocument.mock.calls[0][1] as { invoice_number: string | null };
    expect(payload.invoice_number).not.toBe('FT A/12');
  });

  it('does not confirm a suggested credit note with one tap', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(receipt({ suggested_type: 'NC' }));
    renderPage();
    const confirm = await screen.findByRole('button', { name: 'Está correto' });
    const select = screen.getByLabelText(/Tipo de documento/);
    expect(select).toHaveValue('unclassified');
    expect(select.querySelectorAll('option')[1]).toHaveTextContent('Nota de crédito (sugerido)');
    expect(confirm).toBeDisabled();
    expect(screen.getAllByText('Sugestão: Nota de crédito').length).toBeGreaterThan(0);
    fireEvent.click(confirm);
    expect(updateDocument).not.toHaveBeenCalled();
    fireEvent.change(select, { target: { value: 'NC' } });
    expect(confirm).toBeEnabled();
  });

  it('selects the suggestion with one ArrowDown and confirms it with Enter', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(receipt({ suggested_type: 'FS' }));
    renderPage();
    const select = await screen.findByLabelText(/Tipo de documento/);
    const confirm = screen.getByRole('button', { name: 'Está correto' });
    const options = select.querySelectorAll('option');
    expect(select).toHaveValue('unclassified');
    expect(confirm).toBeDisabled();
    expect(options[0]).toHaveValue('unclassified');
    expect(options[1]).toHaveValue('FS');
    expect(options[1]).toHaveTextContent('(sugerido)');

    select.focus();
    fireEvent.keyDown(select, { key: 'ArrowDown' });
    fireEvent.change(select, { target: { value: 'FS' } });
    expect(confirm).toBeEnabled();
    const hint = document.getElementById('confirm-type-hint');
    expect(hint).toHaveTextContent(SUGGESTED_TYPE_HINT);
    expect(hint).toHaveClass('invisible');
    expect(confirm.getAttribute('aria-describedby') ?? '').not.toContain('confirm-type-hint');

    const tabbable = Array.from(document.querySelectorAll<HTMLElement>('a, button, input, select, textarea')).filter(
      (element) => !element.hasAttribute('disabled') && element.tabIndex !== -1,
    );
    expect(tabbable[tabbable.indexOf(select) + 1]).toBe(confirm);

    confirm.focus();
    fireEvent.keyDown(confirm, { key: 'Enter' });
    fireEvent.click(confirm);
    await waitFor(() => expect(updateDocument).toHaveBeenCalledTimes(1));
    expect(updateDocument).toHaveBeenCalledWith('doc-v6', {
      document_type: 'FS',
      status: 'ready',
    });
  });

  it('sends one confirmation when Está correto is pressed twice', async () => {
    let release: () => void = () => {};
    updateDocument.mockImplementation(() => new Promise((resolve) => {
      release = () => resolve(receipt());
    }));
    renderPage();
    const select = await screen.findByLabelText(/Tipo de documento/);
    fireEvent.change(select, { target: { value: 'FT' } });
    const confirm = screen.getByRole('button', { name: 'Está correto' });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(updateDocument).toHaveBeenCalledTimes(1);
    release();
    await waitFor(() => expect(updateDocument).toHaveBeenCalledTimes(1));
  });

  it('keeps the supplier doubt in the action bar without blocking confirmation', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(
      receipt({
        field_confidence: { vendor_name: 40 },
        status: 'needs_review',
      }),
    );
    renderPage();
    const instruction = await screen.findByText('Confirme o fornecedor:');
    expect(instruction.closest('[data-testid="receipt-action-bar"]')).not.toBeNull();
    expect(instruction).toHaveClass('shrink-0', 'whitespace-nowrap');
    expect(instruction.closest('p')).toHaveClass('gap-1');
    expect(instruction.nextElementSibling).toHaveClass('truncate', 'min-w-0', 'font-semibold');
    expect(instruction.nextElementSibling?.textContent?.startsWith(' ')).toBe(false);
    fireEvent.change(screen.getByLabelText(/Tipo de documento/), { target: { value: 'FS' } });
    expect(screen.getByRole('button', { name: 'Está correto' })).toBeEnabled();
  });

  it('shows a NIF that fails the check as unverified', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(receipt({ vendor_nif: '123456780' }));
    renderPage();
    const nif = await screen.findByText('NIF 123 456 780 (não verificado)');
    expect(nif).not.toHaveAttribute('aria-label');
  });

  it('confirms a non-QR receipt only after an explicit type pick, without the suggested number', async () => {
    renderPage();
    const confirm = await screen.findByRole('button', { name: 'Está correto' });
    fireEvent.change(screen.getByLabelText(/Tipo de documento/), { target: { value: 'NC' } });
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);
    await waitFor(() => expect(updateDocument).toHaveBeenCalledTimes(1));
    expect(updateDocument).toHaveBeenCalledWith('doc-v6', {
      document_type: 'NC',
      status: 'ready',
    });
  });

  it('explains why Está correto is disabled when no type is suggested', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(receipt({ suggested_type: null }));
    renderPage();
    const confirm = await screen.findByRole('button', { name: 'Está correto' });
    expect(confirm).toBeDisabled();
    expect(confirm).toHaveAccessibleDescription('Escolha o tipo de documento para confirmar.');
    expect(screen.getByLabelText('Tipo de documento')).toHaveValue('unclassified');
  });

  it('keeps Está correto for a receipt that already has a concrete type', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(
      receipt({ document_type: 'FT', invoice_number: 'FT A/1', status: 'needs_review' }),
    );
    renderPage();
    const confirm = await screen.findByRole('button', { name: 'Está correto' });
    expect(screen.queryByLabelText('Tipo de documento')).not.toBeInTheDocument();
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(updateDocument).toHaveBeenCalledWith('doc-v6', { status: 'ready' }),
    );
  });
});
