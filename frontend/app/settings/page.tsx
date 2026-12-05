'use client';

import { useEffect, useRef, useState } from 'react';
import { Download, Loader2, X } from 'lucide-react';
import { AppLayout } from '@/components/layout/AppLayout';
import { useAuth } from '@/components/providers/AuthProvider';
import { SignOutConfirm } from '@/components/settings/SignOutConfirm';
import { DeleteAccountSheet } from '@/components/settings/DeleteAccountSheet';
import { RateLimitNotice } from '@/components/RateLimitNotice';
import { ACCOUNT_DELETED_TEXT, SignOutSessionButton } from '@/app/AccountDeletedNotice';
import { api } from '@/lib/api';
import { rateLimitWait, useRetryCountdown } from '@/lib/rateLimit';
import { softDisabled } from '@/lib/softDisabled';
import { RateLimitButtonText } from '@/components/RateLimitButtonText';

const EXPORT_FAILED = 'Não foi possível exportar os seus dados. Tente novamente.';

/** A hung account check gives up and shows the normal page, the same as a failed check. */
const ACCOUNT_STATUS_TIMEOUT_MS = 8000;
/** A fast check must not flash the spinner. It stays invisible until this delay. */
const PENDING_SPINNER_DELAY_MS = 300;

function PendingSignOutSlot({ spinnerVisible }: { spinnerVisible: boolean }) {
  return (
    <div
      data-testid="pending-sign-out-slot"
      aria-busy="true"
      aria-hidden="true"
      className="mt-4 flex h-11 w-full items-center justify-center rounded-md border border-[var(--ff-border)]"
    >
      <Loader2
        className={`h-4 w-4 animate-spin text-gray-900 motion-reduce:animate-none ${spinnerVisible ? '' : 'opacity-0'}`}
        aria-hidden="true"
      />
    </div>
  );
}

function focusMovesToDeletedSignOut(active: Element | null, exportButton: HTMLElement | null): boolean {
  if (active == null || active === document.body || active === document.documentElement) return true;
  if (!(active instanceof Element)) return false;
  if (exportButton != null && (active === exportButton || exportButton.contains(active))) return true;
  const danger = document.getElementById('danger-heading')?.closest('section');
  if (danger?.contains(active)) return true;
  const data = document.getElementById('data-heading')?.closest('section');
  if (data?.contains(active)) return true;
  const account = document.getElementById('account-heading')?.closest('section');
  // Enviar comentários stays. The account Terminar sessão button does not.
  if (account?.contains(active) && active.closest('button')) return true;
  return false;
}

/** On unless NEXT_PUBLIC_ACCOUNT_EXPORT=0, which matches a backend with ACCOUNT_EXPORT_ENABLED=false. */
const accountExportEnabled = () => process.env.NEXT_PUBLIC_ACCOUNT_EXPORT !== '0';

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export default function SettingsPage() {
  return (
    <AppLayout eyebrow="Conta" title="Definições">
      <SettingsContent />
    </AppLayout>
  );
}

function SettingsContent() {
  const { user, signOut } = useAuth();
  const [confirmSignOut, setConfirmSignOut] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [accountStatus, setAccountStatus] = useState<'pending' | 'active' | 'deleted'>('pending');
  const [focusDeletedSignOut, setFocusDeletedSignOut] = useState(false);
  const exportButtonRef = useRef<HTMLButtonElement>(null);
  const exportWait = useRetryCountdown();
  const exportEnabled = accountExportEnabled();
  const name = user?.name?.trim();
  const accountPending = accountStatus === 'pending';
  const [pendingCue, setPendingCue] = useState(false);
  const pendingCueOnce = useRef(false);

  useEffect(() => {
    if (!accountPending) {
      setPendingCue(false);
      return;
    }
    const timer = window.setTimeout(() => {
      if (pendingCueOnce.current) return;
      pendingCueOnce.current = true;
      setPendingCue(true);
    }, PENDING_SPINNER_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [accountPending]);

  useEffect(() => {
    let settled = false;
    const apply = (next: 'active' | 'deleted') => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      setAccountStatus((status) => (next === 'deleted' ? 'deleted' : status === 'deleted' ? status : 'active'));
    };
    const timer = window.setTimeout(() => apply('active'), ACCOUNT_STATUS_TIMEOUT_MS);
    api.getDocuments({ page_size: 1 }).then(
      () => apply('active'),
      (err) => {
        const gone = typeof err === 'object' && err !== null && 'status' in err && Number((err as { status: unknown }).status) === 410;
        apply(gone ? 'deleted' : 'active');
      },
    );
    return () => {
      settled = true;
      window.clearTimeout(timer);
    };
  }, []);

  const accountDeleted = accountStatus === 'deleted';
  const accountReady = accountStatus !== 'pending';

  const exportData = async () => {
    setExporting(true);
    setExportError(null);
    try {
      const { blob, filename } = await api.downloadAccountExport();
      saveBlob(blob, filename);
    } catch (err) {
      const wait = rateLimitWait(err);
      if (wait !== null) {
        exportWait.start(wait);
      } else {
        const gone = typeof err === 'object' && err !== null && 'status' in err && Number((err as { status: unknown }).status) === 410;
        if (gone) {
          setAccountStatus('deleted');
          setFocusDeletedSignOut(focusMovesToDeletedSignOut(document.activeElement, exportButtonRef.current));
          setExportError(null);
        } else {
          setExportError(EXPORT_FAILED);
        }
      }
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-8 px-4 pt-6 md:px-0">
      <section aria-labelledby="account-heading">
        <h2 id="account-heading" className="sr-only">
          Conta
        </h2>
        <p role="status" data-testid="account-pending-status" className="sr-only">
          {pendingCue ? 'A carregar…' : ''}
        </p>
        <dl className="card divide-y divide-[var(--ff-border)]">
          {name && (
            <div className="px-4 py-3">
              <dt className="text-sm text-[var(--ff-text-muted)]">Nome</dt>
              <dd className="mt-0.5 text-[var(--ff-text)]">{name}</dd>
            </div>
          )}
          <div className="px-4 py-3">
            <dt className="text-sm text-[var(--ff-text-muted)]">Email</dt>
            <dd className="mt-0.5 text-[var(--ff-text)] break-all">{user?.email}</dd>
          </div>
        </dl>

        {accountStatus === 'pending' ? (
          <PendingSignOutSlot spinnerVisible={pendingCue} />
        ) : !accountDeleted ? (
          <button
            type="button"
            onClick={() => setConfirmSignOut(true)}
            className="mt-4 w-full btn-secondary px-4 py-2 text-base min-h-11"
          >
            Terminar sessão
          </button>
        ) : null}
        <a
          href="mailto:contacto@invoflow.pt?subject=Feedback%20Invoflow"
          className="mt-3 inline-flex min-h-11 items-center rounded text-sm font-medium text-[var(--ff-accent)] underline-offset-2 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-[#143D32]"
        >
          Enviar comentários
        </a>
        <p className="text-sm text-[var(--ff-text-muted)]">contacto@invoflow.pt</p>
      </section>

      {accountReady && !accountDeleted && (
      <section aria-labelledby="data-heading">
        <h2 id="data-heading" className="sr-only">
          Dados
        </h2>
        {exportEnabled ? (
          <>
            <button
              ref={exportButtonRef}
              type="button"
              {...softDisabled(exporting || exportWait.seconds !== null)}
              onClick={exportData}
              aria-busy={exporting || undefined}
              aria-describedby="export-description"
              className="w-full btn-secondary btn-md min-h-11 gap-2"
            >
              {exportWait.seconds !== null ? (
                <RateLimitButtonText />
              ) : (
                <>
                  {exporting ? (
                    <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                  ) : (
                    <Download className="w-4 h-4" aria-hidden="true" />
                  )}
                  Exportar os meus dados
                </>
              )}
            </button>
            <p id="export-description" className="mt-2 text-sm text-[var(--ff-text-muted)]">
              Um ficheiro ZIP com os seus recibos, os dados de cada documento e o IVA das vendas que introduziu.
            </p>
            <RateLimitNotice seconds={exportWait.seconds} className="mt-3" />
            <p role="status" className="sr-only">
              {exporting ? 'A preparar o ficheiro…' : ''}
            </p>
          </>
        ) : (
          <>
            <button
              type="button"
              disabled
              aria-describedby="export-unavailable"
              className="w-full btn-secondary btn-md min-h-11 gap-2"
            >
              <Download className="w-4 h-4" aria-hidden="true" />
              Exportar os meus dados
            </button>
            <p id="export-unavailable" className="mt-2 text-sm text-[var(--ff-text-muted)]">
              Disponível em breve
            </p>
          </>
        )}
      </section>
      )}

      {accountDeleted ? (
        <section aria-labelledby="settings-deleted-message" className="border-t border-[var(--ff-border)] pt-6">
          <div role="alert">
            <h2 id="settings-deleted-message" className="text-sm font-semibold text-[var(--ff-text)]">
              {ACCOUNT_DELETED_TEXT}
            </h2>
            <SignOutSessionButton autoFocus={focusDeletedSignOut} describedBy="settings-deleted-message" />
          </div>
        </section>
      ) : accountReady ? (
        <section aria-labelledby="danger-heading" className="border-t border-[var(--ff-border)] pt-6">
          <h2 id="danger-heading" className="text-sm font-semibold text-[var(--ff-danger)]">
            Zona de perigo
          </h2>
          <button
            type="button"
            onClick={() => setDeleteOpen(true)}
            className="mt-3 btn-ghost-danger btn-md min-h-11 -ml-4"
          >
            Eliminar conta
          </button>
        </section>
      ) : null}

      {confirmSignOut && (
        <SignOutConfirm onCancel={() => setConfirmSignOut(false)} onConfirm={() => signOut('/')} />
      )}

      {exportError && (
        <div
          role="alert"
          className="fixed inset-x-4 bottom-24 z-50 mx-auto max-w-lg card flex items-start gap-3 p-4 shadow-lg border-[var(--ff-danger)] lg:bottom-6"
        >
          <p className="flex-1 text-sm text-[var(--ff-danger)]">{exportError}</p>
          <button
            type="button"
            onClick={() => setExportError(null)}
            aria-label="Fechar"
            className="-m-2 h-11 w-11 shrink-0 inline-flex items-center justify-center text-[var(--ff-text-muted)]"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      )}

      {deleteOpen && (
        <DeleteAccountSheet
          onClose={() => setDeleteOpen(false)}
          onDelete={() => api.deleteAccount()}
          onDeleted={() => {
            sessionStorage.setItem('invoflow-conta-eliminada', '1');
            signOut('/?conta=eliminada');
          }}
        />
      )}
    </div>
  );
}
