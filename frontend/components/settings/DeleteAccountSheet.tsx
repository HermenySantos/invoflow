'use client';

import { useEffect, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { ModalLayer } from '@/components/layout/ModalLayer';
import { RateLimitNotice } from '@/components/RateLimitNotice';
import { RATE_LIMIT_HOUR_FALLBACK_SECONDS, rateLimitWait, useRetryCountdown } from '@/lib/rateLimit';
import { softDisabled } from '@/lib/softDisabled';

export const DELETE_CONFIRM_WORD = 'ELIMINAR';

export const DELETE_ACCOUNT_BODY =
  'Eliminar a conta apaga os documentos, os ficheiros guardados e os dados desta conta. Esta ação não pode ser anulada.';

const DELETE_ACCOUNT_FALLBACK = 'Não foi possível eliminar a conta. Tente novamente.';

/** Exact, case-sensitive match: no trimming, so a trailing space does not confirm. */
export const isDeleteConfirmed = (typed: string) => typed === DELETE_CONFIRM_WORD;

function deleteFailureText(err: unknown): string {
  if (!err || typeof err !== 'object' || !('status' in err) || !('message' in err)) {
    return DELETE_ACCOUNT_FALLBACK;
  }
  const message = (err as { message?: unknown }).message;
  if (typeof message === 'string' && message.trim() && message !== 'Account delete failed') {
    return message;
  }
  return DELETE_ACCOUNT_FALLBACK;
}

interface DeleteAccountSheetProps {
  onClose: () => void;
  /** Calls DELETE /api/account. The button stays on step 1 until this is passed and NEXT_PUBLIC_ACCOUNT_DELETE=1. */
  onDelete?: () => Promise<void>;
  onDeleted: () => void;
}

export function DeleteAccountSheet({ onClose, onDelete, onDeleted }: DeleteAccountSheetProps) {
  const enabled = Boolean(onDelete) && process.env.NEXT_PUBLIC_ACCOUNT_DELETE === '1';
  const [step, setStep] = useState<1 | 2>(1);
  const [typed, setTyped] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const confirmRef = useRef<HTMLInputElement>(null);
  const busyRef = useRef(false);
  const retry = useRetryCountdown();

  const close = () => {
    if (!busy) onClose();
  };

  useEffect(() => {
    if (step === 2) confirmRef.current?.focus();
  }, [step]);

  const confirm = async () => {
    if (!onDelete || !isDeleteConfirmed(typed) || busyRef.current || retry.seconds !== null) return;
    busyRef.current = true;
    setBusy(true);
    setError(null);
    try {
      await onDelete();
      onDeleted();
    } catch (err) {
      const wait = rateLimitWait(err, RATE_LIMIT_HOUR_FALLBACK_SECONDS);
      if (wait !== null) {
        setError(null);
        retry.start(wait);
      } else {
        retry.clear();
        setError(deleteFailureText(err));
      }
      busyRef.current = false;
      setBusy(false);
    }
  };

  return (
    <ModalLayer
      layer="sheet"
      onClose={close}
      className="flex items-end sm:items-center justify-center p-4 pb-[calc(1rem+env(safe-area-inset-bottom,0px))] bg-black/50"
    >
      <div
        role="alertdialog"
        aria-modal="true"
        aria-busy={busy || undefined}
        aria-labelledby="delete-account-title"
        aria-describedby="delete-account-body"
        className="bg-[var(--ff-surface)] rounded-t-2xl sm:rounded-2xl shadow-xl w-full max-w-sm p-6"
      >
        <h2 id="delete-account-title" className="text-lg font-semibold text-[var(--ff-text)]">
          Eliminar a conta?
        </h2>
        <p id="delete-account-body" className="mt-3 text-sm text-[var(--ff-text-muted)]">
          {DELETE_ACCOUNT_BODY}
        </p>

        {step === 1 ? (
          <>
            {!enabled && (
              <p id="delete-account-unavailable" className="mt-3 text-sm text-[var(--ff-text-muted)]">
                A eliminação de conta ainda não está disponível.
              </p>
            )}
            <div className="mt-6 flex flex-col gap-3">
              <button type="button" data-autofocus onClick={close} className="w-full whitespace-nowrap btn-secondary btn-md min-h-11">
                Cancelar
              </button>
              <button
                type="button"
                onClick={() => setStep(2)}
                disabled={!enabled}
                aria-describedby={enabled ? undefined : 'delete-account-unavailable'}
                className="w-full whitespace-nowrap btn-secondary btn-md min-h-11"
              >
                Continuar
              </button>
            </div>
          </>
        ) : (
          <form
            className="mt-4"
            onSubmit={(e) => {
              e.preventDefault();
              void confirm();
            }}
          >
            <label htmlFor="delete-account-confirm" className="block text-sm text-[var(--ff-text)] mb-1">
              Escreva ELIMINAR para confirmar
            </label>
            <input
              ref={confirmRef}
              id="delete-account-confirm"
              type="text"
              autoComplete="off"
              autoCorrect="off"
              spellCheck={false}
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              readOnly={busy}
              aria-disabled={busy || undefined}
              className="input"
              aria-invalid={error ? true : undefined}
              aria-describedby="delete-account-error"
            />
            <p
              id="delete-account-error"
              role="alert"
              className={error ? 'mt-2 text-sm text-[var(--ff-danger)]' : 'sr-only'}
            >
              {error ?? ''}
            </p>
            <RateLimitNotice seconds={retry.seconds} className="mt-2" />
            <div className="mt-6 flex flex-col gap-3">
              <button type="button" onClick={close} disabled={busy} className="w-full whitespace-nowrap btn-secondary btn-md min-h-11">
                Cancelar
              </button>
              <button
                type="submit"
                disabled={!isDeleteConfirmed(typed)}
                {...softDisabled(busy || retry.seconds !== null)}
                aria-busy={busy || undefined}
                className="w-full whitespace-nowrap btn-danger btn-md min-h-11 gap-2"
              >
                {busy && <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />}
                Eliminar conta
              </button>
            </div>
          </form>
        )}
      </div>
    </ModalLayer>
  );
}
