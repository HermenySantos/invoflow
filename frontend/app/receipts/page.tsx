'use client';

import { useState, useEffect, useCallback } from "react";
import { ACCOUNT_DELETED_TEXT, SignOutSessionButton } from '@/app/AccountDeletedNotice';
import { AppLayout } from '@/components/layout/AppLayout';
import { PtDateInput } from '@/components/forms/PtDateInput';
import { api, Document } from '@/lib/api';
import {
  getExpenseCategoryInfo,
  EXPENSE_CATEGORY_LIST,
} from "@/lib/categories";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle,
  Clock,
  XCircle,
  ChevronRight,
  Link2,
  RefreshCw,
  Search,
  Tag,
  UtensilsCrossed,
  Car,
  Zap,
  Fuel,
  Heart,
  GraduationCap,
  Home,
  Briefcase,
  Megaphone,
  Wrench,
  Monitor,
} from "lucide-react";
import { clsx } from 'clsx';
import Link from 'next/link';
import { ReceiptSlipIcon } from '@/components/icons/ReceiptSlipIcon';
import { EFATURA_FIGURES_COPIED } from '@/lib/efaturaLink';

// Map icon name strings to Lucide components
const ICON_MAP: Record<string, React.ComponentType<{ className?: string }>> = {
  UtensilsCrossed, Car, Zap, Fuel, Heart, GraduationCap, Home,
  Briefcase, Megaphone, Wrench, Monitor, Tag,
};

// Warnings that hold until the user resolves an e-Fatura clash on this row.
const EFATURA_CLASH_CODES = new Set(["efatura_not_imported", "efatura_identity_conflict"]);

function reviewHoldText(review: NonNullable<Document["efatura_review"]>): string {
  if (review.related_is_efatura) {
    const vendor = review.related_vendor_name ? ` (${review.related_vendor_name})` : "";
    const shown = review.related_invoice_number ?? "sem número";
    if (review.related_original_number) {
      return `Pode corresponder ao documento do e-Fatura ${review.related_original_number}${vendor}, que foi renumerado para ${shown}. Reveja os dois.`;
    }
    return `Pode corresponder ao documento do e-Fatura ${shown}${vendor}. Reveja os dois.`;
  }
  const parts = [review.related_invoice_number, review.related_vendor_name].filter(Boolean);
  const receipt =
    parts.length === 2 ? `${parts[0]} (${parts[1]})` : parts[0] ?? "sem número";
  return `Pode corresponder ao recibo ${receipt}. Reveja os dois.`;
}

export default function ReceiptsPage() {
  const [documents, setDocuments] = useState<Document[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeCategory, setActiveCategory] = useState<string | null>(null);
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const hasFilters = Boolean(activeCategory || search || dateFrom || dateTo);
  // A new account sees only the first-run prompt; filters arrive with the first receipt
  // and then stay, so clearing a filter that matched nothing does not unmount the inputs.
  const [hasSeenDocuments, setHasSeenDocuments] = useState(false);
  const showFilters = hasSeenDocuments || documents.length > 0 || hasFilters;

  // Search after the user pauses typing, not on every key.
  useEffect(() => {
    const timer = setTimeout(() => setSearch(searchInput.trim()), 300);
    return () => clearTimeout(timer);
  }, [searchInput]);

  const fetchDocuments = useCallback(async (category?: string | null) => {
    try {
      setIsLoading(true);
      setError(null);
      const data = await api.getDocuments({
        page_size: 50,
        expense_category: category || undefined,
        q: search || undefined,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
      });
      setDocuments(data.documents);
      if (data.documents.length > 0) setHasSeenDocuments(true);
    } catch (err) {
      const status = err && typeof err === 'object' && 'status' in err ? Number((err as { status: unknown }).status) : 0;
      setError(status === 410 ? ACCOUNT_DELETED_TEXT : 'Não foi possível carregar os recibos.');
      console.error(err);
    } finally {
      setIsLoading(false);
    }
  }, [search, dateFrom, dateTo]);

  useEffect(() => {
    fetchDocuments(activeCategory);
  }, [activeCategory, fetchDocuments]);

  // Receipts are read in the background after upload; refresh quietly until done.
  const hasProcessing = documents.some((d) => d.status === 'processing');
  useEffect(() => {
    if (!hasProcessing) return;
    const timer = setInterval(async () => {
      try {
        const data = await api.getDocuments({
          page_size: 50,
          expense_category: activeCategory || undefined,
          q: search || undefined,
          date_from: dateFrom || undefined,
          date_to: dateTo || undefined,
        });
        setDocuments(data.documents);
      } catch {
        // Keep showing what we have; the next tick retries.
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [hasProcessing, activeCategory, search, dateFrom, dateTo]);

  const handleCategoryFilter = (key: string | null) => {
    setActiveCategory(key);
  };

  const formatDate = (dateStr: string | null) => {
    if (!dateStr) return 'Sem data';
    return new Date(dateStr).toLocaleDateString('pt-PT', {
      day: 'numeric',
      month: 'short',
    });
  };

  const formatCurrency = (value: string | null) => {
    if (!value) return '-';
    const num = parseFloat(value);
    return new Intl.NumberFormat('pt-PT', {
      style: 'currency',
      currency: 'EUR',
    }).format(num);
  };

  const getStatusInfo = (
    status: Document["status"],
  ): { icon: React.ReactNode; label: string } => {
    switch (status) {
      case "ready":
        return {
          icon: (
            <CheckCircle
              className="w-4 h-4 text-success-500"
              aria-hidden="true"
            />
          ),
          label: "Pronto",
        };
      case "needs_review":
        return {
          icon: (
            <AlertCircle
              className="w-4 h-4 text-warning-500"
              aria-hidden="true"
            />
          ),
          label: "Por rever",
        };
      case "processing":
      case "pending":
        return {
          icon: (
            <Clock
              className="w-4 h-4 text-gray-400 animate-pulse"
              aria-hidden="true"
            />
          ),
          label: "A processar",
        };
      case "failed":
        return {
          icon: (
            <XCircle className="w-4 h-4 text-danger-500" aria-hidden="true" />
          ),
          label: "Falhou",
        };
      default:
        return { icon: null, label: "Desconhecido" };
    }
  };

  return (
    <AppLayout title="Recibos">
      <section className="p-4 md:px-0" aria-label="Lista de recibos">
        {showFilters ? (
          <div className="mb-3 space-y-2">
            <label className="relative block">
              <span className="sr-only">Procurar recibos</span>
              <Search
                className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2"
                aria-hidden="true"
              />
              <input
                type="search"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Fornecedor, NIF ou nº da fatura"
                className="input pl-9"
              />
            </label>
            <div className="flex gap-2">
              <PtDateInput
                label="De"
                value={dateFrom}
                onChange={setDateFrom}
                className="flex-1 min-w-0"
                labelClassName="block text-xs text-gray-500"
                inputClassName="input mt-1 min-h-11 lg:min-h-0"
              />
              <PtDateInput
                label="Até"
                value={dateTo}
                onChange={setDateTo}
                className="flex-1 min-w-0"
                labelClassName="block text-xs text-gray-500"
                inputClassName="input mt-1 min-h-11 lg:min-h-0"
              />
            </div>
          </div>
        ) : null}
        {isLoading ? (
          <div
            className="space-y-3"
            role="status"
            aria-label="A carregar recibos"
          >
            {[1, 2, 3].map((i) => (
              <div
                key={i}
                className="card p-4 animate-pulse"
                aria-hidden="true"
              >
                <div className="flex items-center gap-3">
                  <div className="w-12 h-12 bg-gray-200 rounded-lg" />
                  <div className="flex-1">
                    <div className="h-4 bg-gray-200 rounded w-1/2 mb-2" />
                    <div className="h-3 bg-gray-200 rounded w-1/3" />
                  </div>
                </div>
              </div>
            ))}
            <span className="sr-only">A carregar recibos...</span>
          </div>
        ) : error ? (
          <div className="card p-6 text-center" role="alert">
            <AlertCircle
              className="w-12 h-12 text-danger-500 mx-auto mb-3"
              aria-hidden="true"
            />
            <p id={error === ACCOUNT_DELETED_TEXT ? 'receipts-deleted-message' : undefined} className="text-gray-600">{error}</p>
            {error === ACCOUNT_DELETED_TEXT ? (
              <SignOutSessionButton describedBy="receipts-deleted-message" />
            ) : (
              <button
                onClick={() => fetchDocuments(activeCategory)}
                className="btn-secondary btn-md mt-4"
              >
                Tentar de novo
              </button>
            )}
          </div>
        ) : documents.length === 0 && !hasFilters ? (
          <div className="card p-8 text-center">
            <ReceiptSlipIcon className="w-6 h-6 text-[var(--ff-accent)] mx-auto mb-4" />
            <h2 className="text-lg font-medium text-gray-900 mb-1">
              Ainda sem recibos
            </h2>
            <p className="text-gray-500 mb-4">
              Carregue um PDF ou uma foto para estimar o IVA
            </p>
            <Link href="/upload" className="btn-primary btn-md">
              Carregar recibo
            </Link>
          </div>
        ) : (
          <>
            {/* Category filter chips: a swipeable row on a narrow phone; from sm they wrap so every chip stays reachable. */}
            <div className="flex gap-2 overflow-x-auto pb-2 -mx-4 px-4 no-scrollbar mb-1 sm:flex-wrap sm:overflow-visible sm:mx-0 sm:px-0">
              <button
                onClick={() => handleCategoryFilter(null)}
                className={clsx(
                  "flex-shrink-0 min-h-11 lg:min-h-10 px-4 py-2 rounded-full text-sm font-medium transition-colors touch-manipulation",
                  activeCategory === null
                    ? "bg-gray-900 text-white"
                    : "bg-gray-100 text-gray-600",
                )}
              >
                Todos
              </button>
              {EXPENSE_CATEGORY_LIST.map((cat) => {
                const IconComp = ICON_MAP[cat.icon] || Tag;
                const isActive = activeCategory === cat.key;
                return (
                  <button
                    key={cat.key}
                    onClick={() => handleCategoryFilter(cat.key)}
                    className={clsx(
                      "flex-shrink-0 flex items-center gap-1.5 min-h-11 lg:min-h-10 px-4 py-2 rounded-full text-sm font-medium transition-colors touch-manipulation",
                      isActive
                        ? `${cat.color} ${cat.textColor} ring-1 ring-current`
                        : "bg-gray-100 text-gray-600",
                    )}
                  >
                    <IconComp className="w-3.5 h-3.5" aria-hidden="true" />
                    {cat.label}
                  </button>
                );
              })}
            </div>

            {/* Refresh button */}
            <div className="flex justify-end mb-3">
              <button
                onClick={() => fetchDocuments(activeCategory)}
                className="btn-secondary btn-sm min-h-11 lg:min-h-0 flex items-center gap-1 touch-manipulation"
                aria-label="Atualizar lista"
              >
                <RefreshCw className="w-4 h-4" aria-hidden="true" />
                Atualizar
              </button>
            </div>

            {/* Empty filtered state */}
            {documents.length === 0 && hasFilters ? (
              <div className="card p-6 text-center">
                <ReceiptSlipIcon className="w-6 h-6 text-[var(--ff-accent)] mx-auto mb-3" />
                <p className="text-gray-500">Nenhum recibo corresponde aos filtros</p>
                <button
                  onClick={() => {
                    handleCategoryFilter(null);
                    setSearchInput("");
                    setDateFrom("");
                    setDateTo("");
                  }}
                  className="btn-secondary btn-sm min-h-11 lg:min-h-0 mt-3 touch-manipulation"
                >
                  Limpar filtros
                </button>
              </div>
            ) : null}

            {/* Document list */}
            <ul
              className="space-y-2 list-none p-0 m-0"
              role="list"
              aria-label="Os seus recibos"
            >
              {documents.map((doc) => {
                const statusInfo = getStatusInfo(doc.status);
                const vendorName =
                  doc.vendor_name || "Fornecedor por preencher";
                const date = formatDate(doc.document_date || doc.created_at);
                const amount = formatCurrency(doc.gross_amount);
                const catInfo = getExpenseCategoryInfo(doc.expense_category);
                const categoryLabel = doc.expense_category ? catInfo.label : 'Sem categoria';
                const CatIcon = ICON_MAP[catInfo.icon] || Tag;
                const hasError = doc.validation_warnings?.some(
                  (w) => w.severity === "error",
                );
                const hasWarning =
                  !hasError &&
                  doc.validation_warnings?.some(
                    (w) => w.severity === "warning",
                  );
                const linkedAtPair = doc.linked_at_pair;
                const linkedAtAria = linkedAtPair
                  ? `, e-Fatura n.º ${linkedAtPair.invoice_number}`
                  : "";
                const reviewNote = doc.efatura_review
                  ? reviewHoldText(doc.efatura_review)
                  : null;
                const heldNumber = reviewNote ? doc.invoice_number?.trim() || null : null;
                const reviewAria = reviewNote
                  ? `${heldNumber ? `, e-Fatura n.º ${heldNumber}` : ""}, Em revisão: ${reviewNote}`
                  : "";
                const efaturaClash = doc.validation_warnings?.find((w) =>
                  EFATURA_CLASH_CODES.has(w.code),
                );
                const clashAria = efaturaClash
                  ? `, e-Fatura por resolver: ${efaturaClash.message}`
                  : "";
                const linkTag = !doc.efatura_link
                  ? ''
                  : doc.efatura_link.figures_copied
                    ? EFATURA_FIGURES_COPIED
                    : 'e-Fatura';
                const linkNotice = linkTag ? `, ${linkTag}` : '';

                return (
                  <li key={doc.id}>
                    <Link
                      href={`/receipts/${doc.id}`}
                      className="card p-4 flex items-center gap-3 hover:bg-gray-50 transition-colors"
                      aria-label={`${vendorName}, ${date}, ${amount}, ${categoryLabel}, Estado: ${statusInfo.label}${linkedAtAria}${linkNotice}${reviewAria}${clashAria}`}
                    >
                      {/* Category icon */}
                      <div
                        className={`w-10 h-10 rounded-lg ${catInfo.color} flex items-center justify-center flex-shrink-0`}
                        aria-hidden="true"
                      >
                        <CatIcon className={`w-5 h-5 ${catInfo.textColor}`} />
                      </div>

                      {/* Content */}
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-gray-900 truncate">
                            {vendorName}
                          </span>
                          {statusInfo.icon}
                          <span className="sr-only">{statusInfo.label}</span>
                          {doc.fictional ? (
                            <span className="text-xs text-amber-800">dados fictícios</span>
                          ) : null}
                          {hasError && (
                            <AlertTriangle
                              className="w-4 h-4 text-red-500 flex-shrink-0"
                              aria-label="Erro de validação"
                            />
                          )}
                          {hasWarning && (
                            <AlertTriangle
                              className="w-4 h-4 text-amber-500 flex-shrink-0"
                              aria-label="Aviso de validação"
                            />
                          )}
                        </div>
                        <div className="text-sm text-gray-500 sm:flex sm:items-start sm:gap-x-2">
                          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 sm:flex-shrink-0">
                            <span>{date}</span>
                            <span aria-hidden="true">·</span>
                            <span className="font-medium text-gray-700">
                              {amount}
                            </span>
                            <span aria-hidden="true">·</span>
                            <span className={`${catInfo.textColor} text-xs`}>
                              {categoryLabel}
                            </span>
                          </div>
                          {linkedAtPair ? (
                            <span className="mt-1 flex w-full min-w-0 basis-full items-start gap-1 text-xs text-gray-500 sm:mt-0 sm:w-auto sm:max-w-full sm:basis-auto">
                              <span className="hidden flex-shrink-0 sm:inline" aria-hidden="true">
                                ·
                              </span>
                              <Link2
                                className="w-3.5 h-3.5 flex-shrink-0"
                                aria-hidden="true"
                              />
                              <span className="min-w-0 break-words">
                                e-Fatura {linkedAtPair.invoice_number}
                              </span>
                            </span>
                          ) : null}
                        </div>
                        {linkTag ? (
                          <p className="mt-1 truncate text-xs text-amber-800" data-testid="efatura-link-tag">
                            {linkTag}
                          </p>
                        ) : null}
                        {reviewNote ? (
                          <p className="mt-1 flex flex-wrap items-start gap-x-2 gap-y-1 text-xs text-amber-800">
                            <span className="flex-shrink-0 rounded-full bg-amber-100 px-2 py-0.5 font-medium">
                              Em revisão
                            </span>
                            {heldNumber ? (
                              <span className="min-w-0 break-words font-medium">
                                e-Fatura {heldNumber}
                              </span>
                            ) : null}
                            <span className="min-w-0 break-words">{reviewNote}</span>
                          </p>
                        ) : null}
                        {efaturaClash ? (
                          <p className="mt-1 flex flex-wrap items-start gap-x-2 gap-y-1 text-xs text-amber-800">
                            <span className="flex-shrink-0 rounded-full bg-amber-100 px-2 py-0.5 font-medium">
                              e-Fatura por resolver
                            </span>
                            <span className="min-w-0 break-words">{efaturaClash.message}</span>
                          </p>
                        ) : null}
                      </div>

                      <ChevronRight
                        className="w-5 h-5 text-gray-400"
                        aria-hidden="true"
                      />
                    </Link>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </section>
    </AppLayout>
  );
}
