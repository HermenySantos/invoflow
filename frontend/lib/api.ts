/**
 * API client for Invoflow backend.
 * Handles all HTTP requests with Clerk authentication.
 */

import { getToken as getClerkToken } from '@clerk/nextjs';
import { readDemoUser } from './demoUser';
import { parseRetryAfter } from './rateLimit';

const API_BASE = '/api';

export interface ApiError {
  message: string;
  status: number;
  /** Seconds from Retry-After, when the response sent one. */
  retryAfter: number | null;
}

/** The {status, message, retryAfter} every failed API call throws, so callers can tell a 429 from a 500. */
async function apiErrorFrom(response: Response, fallbackMessage: string): Promise<ApiError> {
  const error: ApiError = {
    message: fallbackMessage,
    status: response.status,
    retryAfter: parseRetryAfter(response.headers?.get('Retry-After')),
  };
  try {
    const data = await response.json();
    // HTTPException sends {detail}; the global handlers also nest {error: {message}}.
    const detail = typeof data.detail === 'string' ? data.detail : undefined;
    error.message = detail || data.error?.message || data.message || error.message;
  } catch {
    // Ignore JSON parse errors
  }
  return error;
}

class ApiClient {
  /**
   * The Clerk session token, or null when Clerk is off (demo mode) or the user is signed out.
   *
   * Pages fetch on mount, and on a full page load that runs before clerk-js has finished
   * loading. Clerk's getToken waits for Clerk to be ready instead of reading window.Clerk
   * too early, which sent the request without a token and got a 401 (issue: /receipts
   * right after sign-up). Its errors (load timeout, offline) propagate so no request goes
   * out unauthenticated by accident.
   */
  private async getAuthToken(): Promise<string | null> {
    if (typeof window === 'undefined' || !process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY) {
      return null;
    }
    return getClerkToken();
  }

  /** Clerk bearer token when signed in with Clerk; otherwise the demo user's id. */
  private async authHeaders(): Promise<Record<string, string>> {
    const token = await this.getAuthToken();
    if (token) return { Authorization: `Bearer ${token}` };
    const demoUser = typeof window !== 'undefined' ? readDemoUser() : null;
    return demoUser ? { 'X-Mock-User-Id': demoUser.id } : {};
  }

  private async request<T>(
    endpoint: string,
    options: RequestInit = {}
  ): Promise<T> {
    const url = `${API_BASE}${endpoint}`;
    
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      ...(options.headers as Record<string, string> || {}),
    };

    Object.assign(headers, await this.authHeaders());

    const response = await fetch(url, {
      ...options,
      headers,
    });

    if (!response.ok) {
      throw await apiErrorFrom(response, `API Error: ${response.statusText}`);
    }

    // Handle 204 No Content and other empty responses
    if (response.status === 204 || response.headers.get('content-length') === '0') {
      return undefined as T;
    }

    // Handle JSON responses
    const contentType = response.headers.get('content-type');
    if (contentType?.includes('application/json')) {
      return response.json();
    }
    
    return undefined as T;
  }

  // Documents
  async getUploadUrl(filename: string, contentType: string, fileSize: number) {
    return this.request<{
      upload_url: string;
      storage_key: string;
      expires_in: number;
    }>('/documents/upload-url', {
      method: 'POST',
      body: JSON.stringify({ filename, content_type: contentType, file_size: fileSize }),
    });
  }

  async createDocument(data: {
    storage_key: string;
    original_filename: string;
    mime_type: string;
    file_size?: number;
  }) {
    return this.request<Document>('/documents', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async getDocuments(params?: {
    page?: number;
    page_size?: number;
    status?: string;
    expense_category?: string;
    irs_sector?: string;
    q?: string;
    date_from?: string;
    date_to?: string;
    min_amount?: string;
    max_amount?: string;
  }) {
    const searchParams = new URLSearchParams();
    if (params?.page) searchParams.set('page', params.page.toString());
    if (params?.page_size) searchParams.set('page_size', params.page_size.toString());
    if (params?.status) searchParams.set('status', params.status);
    if (params?.expense_category) searchParams.set('expense_category', params.expense_category);
    if (params?.irs_sector) searchParams.set('irs_sector', params.irs_sector);
    if (params?.q) searchParams.set('q', params.q);
    if (params?.date_from) searchParams.set('date_from', params.date_from);
    if (params?.date_to) searchParams.set('date_to', params.date_to);
    if (params?.min_amount) searchParams.set('min_amount', params.min_amount);
    if (params?.max_amount) searchParams.set('max_amount', params.max_amount);
    
    const query = searchParams.toString();
    return this.request<DocumentListResponse>(
      `/documents${query ? `?${query}` : ''}`
    );
  }

  async getDocument(id: string) {
    return this.request<Document>(`/documents/${id}`);
  }

  async updateDocument(
    id: string,
    data: Partial<Document> & { accept_series_mismatch?: boolean },
  ) {
    return this.request<Document>(`/documents/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  }

  async deleteDocument(id: string) {
    return this.request<void>(`/documents/${id}`, {
      method: 'DELETE',
    });
  }

  async copyEfaturaFigures(id: string) {
    return this.request<Document>(`/documents/${id}/efatura-copy`, {
      method: 'POST',
    });
  }

  // Audit Trail
  async getDocumentAuditTrail(documentId: string): Promise<AuditTrailResponse> {
    return this.request<AuditTrailResponse>(`/audit/documents/${documentId}`);
  }

  // Summary
  async getSummary(params?: {
    period_type?: 'month' | 'quarter';
    year?: number;
    month?: number;
    quarter?: number;
  }) {
    const searchParams = new URLSearchParams();
    if (params?.period_type) searchParams.set('period_type', params.period_type);
    if (params?.year) searchParams.set('year', params.year.toString());
    if (params?.month) searchParams.set('month', params.month.toString());
    if (params?.quarter) searchParams.set('quarter', params.quarter.toString());
    
    const query = searchParams.toString();
    return this.request<Summary>(`/summary${query ? `?${query}` : ''}`);
  }

  async downloadExport(params?: {
    period_type?: 'month' | 'quarter';
    year?: number;
    month?: number;
    quarter?: number;
  }) {
    const searchParams = new URLSearchParams();
    if (params?.period_type) searchParams.set('period_type', params.period_type);
    if (params?.year) searchParams.set('year', params.year.toString());
    if (params?.month) searchParams.set('month', params.month.toString());
    if (params?.quarter) searchParams.set('quarter', params.quarter.toString());

    const query = searchParams.toString();
    const response = await fetch(`${API_BASE}/export${query ? `?${query}` : ''}`, {
      headers: await this.authHeaders(),
    });
    if (!response.ok) {
      throw await apiErrorFrom(response, 'Export failed');
    }
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') || '';
    const match = disposition.match(/filename="([^"]+)"/);
    return { blob, filename: match?.[1] || 'Invoflow_Export.zip' };
  }

  /** Every document, VAT-on-sales entry and receipt file of the signed-in user, as one ZIP. */
  async downloadAccountExport() {
    const response = await fetch(`${API_BASE}/account/export`, {
      headers: await this.authHeaders(),
    });
    if (!response.ok) {
      throw await apiErrorFrom(response, 'Account export failed');
    }
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') || '';
    const match = disposition.match(/filename="([^"]+)"/);
    return { blob, filename: match?.[1] || 'Invoflow_meus_dados.zip' };
  }

  /** Permanently erase the signed-in account. The button is gated by NEXT_PUBLIC_ACCOUNT_DELETE. */
  async deleteAccount() {
    const response = await fetch(`${API_BASE}/account`, {
      method: 'DELETE',
      headers: await this.authHeaders(),
    });
    if (!response.ok) {
      throw await apiErrorFrom(response, 'Account delete failed');
    }
  }

  // VAT on Sales
  async upsertVatSales(data: {
    period_type: 'month' | 'quarter';
    year: number;
    period_value: number;
    vat_amount: string;
    notes?: string;
  }) {
    return this.request<VatSalesEntry>('/vat-sales', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async getVatSales(params?: {
    year?: number;
    period_type?: 'month' | 'quarter';
  }) {
    const searchParams = new URLSearchParams();
    if (params?.year) searchParams.set('year', params.year.toString());
    if (params?.period_type) searchParams.set('period_type', params.period_type);

    const query = searchParams.toString();
    return this.request<{ entries: VatSalesEntry[]; total: number }>(
      `/vat-sales${query ? `?${query}` : ''}`
    );
  }

  // File upload helper
  async uploadFile(file: File): Promise<Document> {
    // Step 1: Get presigned upload URL. The URL signs Content-Length to file.size.
    // The browser sets that header from the File; script cannot set it.
    const { upload_url, storage_key } = await this.getUploadUrl(
      file.name,
      file.type,
      file.size
    );

    // Step 2: Upload file to storage (or mock endpoint)
    const uploadResponse = await fetch(upload_url, {
      method: 'PUT',
      body: file,
      headers: {
        'Content-Type': file.type,
      },
    });

    if (!uploadResponse.ok) {
      throw await apiErrorFrom(uploadResponse, 'Failed to upload file');
    }

    // Step 3: Create document record (triggers OCR)
    return this.createDocument({
      storage_key,
      original_filename: file.name,
      mime_type: file.type,
      file_size: file.size,
    });
  }
}

// Types
export interface ValidationWarning {
  code: string;
  message: string;
  severity: 'error' | 'warning' | 'info';
  field: string | null;
}

export interface AuditEntry {
  id: string;
  entity_type: string;
  entity_id: string;
  user_id: string;
  action: string;
  source: string;
  changes_json: string | null;
  created_at: string;
}

export interface AuditTrailResponse {
  entity_type: string;
  entity_id: string;
  entries: AuditEntry[];
  total: number;
}

export interface FieldConfidence {
  vendor_name?: number | null;
  vendor_nif?: number | null;
  invoice_number?: number | null;
  document_date?: number | null;
  net_amount?: number | null;
  vat_amount?: number | null;
  gross_amount?: number | null;
  vat_rate?: number | null;
}

export interface Document {
  id: string;
  user_id: string;
  status: 'pending' | 'processing' | 'ready' | 'needs_review' | 'accountant_review' | 'failed';
  storage_key: string;
  original_filename: string;
  mime_type: string;
  file_size: number | null;
  vendor_name: string | null;
  vendor_nif: string | null;
  invoice_number: string | null;
  document_type: string | null;
  suggested_type?: string | null;
  suggested_invoice_number?: string | null;
  at_document_type?: string | null;
  at_invoice_number?: string | null;
  linked_at_pair?: {
    document_type: string | null;
    invoice_number: string;
  } | null;
  /** Set when an e-Fatura import linked this receipt and left its figures in place. */
  efatura_link?: {
    source_key: string;
    outcome: string;
    warning?: string | null;
    can_copy: boolean;
    /** True while the receipt still shows the figures last copied from this link. */
    figures_copied?: boolean;
    /** What a copy would write. Absent when the payload has no totals. */
    candidate?: {
      vendor_name: string | null;
      invoice_number: string | null;
      document_date: string | null;
      net_amount: string | null;
      vat_amount: string | null;
      gross_amount: string | null;
      vat_rate: string | null;
    } | null;
  } | null;
  /** Set while an e-Fatura row is held for review next to a receipt it may duplicate. */
  efatura_review?: {
    related_document_id: string;
    related_invoice_number: string | null;
    related_vendor_name: string | null;
    /** The related row is an e-Fatura row, not a scan. */
    related_is_efatura?: boolean;
    /** Its AT number, when a user renumbered it. */
    related_original_number?: string | null;
  } | null;
  document_date: string | null;
  net_amount: string | null;
  vat_amount: string | null;
  gross_amount: string | null;
  vat_rate: string | null;
  ocr_confidence: string | null;
  field_confidence: FieldConfidence | null;
  validation_warnings: ValidationWarning[];
  fictional?: boolean;
  review_notes: string | null;
  expense_category: string | null;
  irs_sector: string | null;
  /** % of the VAT the estimate deducts for this receipt */
  deductible_pct: number;
  /** set by the user; null means the category rule applies */
  deductible_pct_override: number | null;
  period_tag: string;
  quarter_tag: string;
  file_url: string | null;
  thumbnail_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentListResponse {
  documents: Document[];
  total: number;
  page: number;
  page_size: number;
  has_more: boolean;
}

export interface ExcludedDocument {
  id: string;
  vendor_name: string | null;
  invoice_number: string | null;
  document_type: string | null;
  status: string;
  reason: string;
}

export interface CategoryBreakdown {
  category: string;
  label: string;
  count: number;
  total: string;
  vat_total?: string;
  deductible_vat?: string;
  deductible_pct?: number;
}

export interface Summary {
  period: string;
  period_type: string;
  year: number;
  period_value: number;
  total_documents: number;
  ready_count: number;
  /** receipts left out of both IVA totals */
  excluded_count?: number;
  excluded_documents?: ExcludedDocument[];
  needs_review_count: number;
  processing_count: number;
  failed_count: number;
  total_gross: string;
  total_net: string;
  total_vat: string;
  /** reviewed receipts only; counts toward the estimate */
  deductible_vat: string;
  /** receipts still in needs_review; not in the estimate */
  deductible_vat_pending: string;
  /** null until the user enters VAT on sales for the period */
  vat_on_sales: string | null;
  /** null while vat_on_sales is null */
  estimated_iva_payable: string | null;
  expense_breakdown: CategoryBreakdown[];
  irs_breakdown: CategoryBreakdown[];
  confidence_percent: number;
  warnings: string[];
}

export interface VatSalesEntry {
  id?: string;
  period_type: 'month' | 'quarter';
  year: number;
  period_value: number;
  vat_amount: string;
  notes?: string;
  created_at?: string;
  updated_at?: string;
}

export const api = new ApiClient();
