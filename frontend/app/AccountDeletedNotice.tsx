'use client';

import { useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useAuth } from '@/components/providers/AuthProvider';

export const ACCOUNT_DELETED_TEXT = 'A sua conta foi eliminada.';
export const ACCOUNT_DELETED_KEY = 'invoflow-conta-eliminada';

export function SignOutSessionButton({ className = 'btn-secondary btn-md mt-4' }: { className?: string }) {
  const { signOut } = useAuth();
  return (
    <button type="button" onClick={() => signOut('/')} className={className}>
      Terminar sessão
    </button>
  );
}

/** Shown once after Eliminar conta, then the query is removed. */
export function AccountDeletedNotice() {
  const params = useSearchParams();
  const router = useRouter();
  const [show, setShow] = useState(false);

  useEffect(() => {
    if (sessionStorage.getItem(ACCOUNT_DELETED_KEY) === '1') setShow(true);
  }, [params]);

  useEffect(() => {
    if (!show) {
      if (params.get('conta') === 'eliminada') router.replace('/');
      return;
    }
    sessionStorage.removeItem(ACCOUNT_DELETED_KEY);
    if (params.get('conta') === 'eliminada') router.replace('/');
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
