'use client';

import { useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';

export const ACCOUNT_DELETED_TEXT = 'A sua conta foi eliminada.';
export const ACCOUNT_DELETED_KEY = 'invoflow-conta-eliminada';

/** Shown once after Eliminar conta, then the query is removed. */
export function AccountDeletedNotice() {
  const params = useSearchParams();
  const router = useRouter();
  const [show, setShow] = useState(false);

  useEffect(() => {
    let frame = 0;
    const marked = sessionStorage.getItem(ACCOUNT_DELETED_KEY) === '1';
    if (params.get('conta') === 'eliminada' && !marked) {
      router.replace('/');
      return;
    }
    if (!marked) return;
    sessionStorage.removeItem(ACCOUNT_DELETED_KEY);
    frame = requestAnimationFrame(() => setShow(true));
    if (params.get('conta') === 'eliminada') router.replace('/');
    return () => cancelAnimationFrame(frame);
  }, [params, router]);

  return (
    <p
      role="status"
      className={show ? 'bg-[#1b4d3e] px-4 py-3 text-center text-sm text-white' : 'sr-only'}
    >
      {show ? ACCOUNT_DELETED_TEXT : ''}
    </p>
  );
}
