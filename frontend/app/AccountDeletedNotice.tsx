'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useAuth } from '@/components/providers/AuthProvider';

export const ACCOUNT_DELETED_TEXT = 'A sua conta foi eliminada.';
export const ACCOUNT_DELETED_KEY = 'invoflow-conta-eliminada';

export function SignOutSessionButton({
  className = 'btn-secondary btn-md mt-4 min-h-11',
  autoFocus = false,
  describedBy,
}: {
  className?: string;
  autoFocus?: boolean;
  describedBy?: string;
}) {
  const { signOut } = useAuth();
  const ref = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!autoFocus) return;
    const frame = requestAnimationFrame(() => ref.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [autoFocus]);
  return (
    <button
      ref={ref}
      type="button"
      onClick={() => signOut('/')}
      className={className}
      aria-describedby={describedBy}
    >
      Terminar sessão
    </button>
  );
}

/** Shown once after Eliminar conta, then the query is removed. */
export function AccountDeletedNotice() {
  const params = useSearchParams();
  const router = useRouter();
  const [show, setShow] = useState(false);
  const replaced = useRef(false);

  // The region is already in the document. The text waits one frame so a live
  // region announces it. This effect does not depend on the query, so replacing
  // the address cannot cancel the frame.
  useEffect(() => {
    if (sessionStorage.getItem(ACCOUNT_DELETED_KEY) !== '1') return;
    const frame = requestAnimationFrame(() => setShow(true));
    return () => cancelAnimationFrame(frame);
  }, []);

  useEffect(() => {
    if (replaced.current) return;
    const spoof = params.get('conta') === 'eliminada';
    if (show) {
      sessionStorage.removeItem(ACCOUNT_DELETED_KEY);
      if (spoof) {
        replaced.current = true;
        router.replace('/');
      }
      return;
    }
    // A query with no marker is a spoof. Clean it, and do not touch the frame
    // that is still waiting to show a real deletion.
    if (spoof && sessionStorage.getItem(ACCOUNT_DELETED_KEY) !== '1') {
      replaced.current = true;
      router.replace('/');
    }
  }, [show, params, router]);

  return (
    <p
      role="status"
      className={show ? 'bg-[#1b4d3e] px-4 py-3 text-center text-sm text-white' : 'sr-only'}
    >
      {show ? ACCOUNT_DELETED_TEXT : ''}
    </p>
  );
}
