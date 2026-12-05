'use client';

import { useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';

export const ACCOUNT_DELETED_TEXT = 'A sua conta foi eliminada.';
const ACCOUNT_DELETED_KEY = 'invoflow-conta-eliminada';

/** Shown once after Eliminar conta, then the query is removed. */
export function AccountDeletedNotice() {
  const params = useSearchParams();
  const router = useRouter();
  const [show, setShow] = useState(false);

  useEffect(() => {
    if (params.get('conta') === 'eliminada') {
      sessionStorage.setItem(ACCOUNT_DELETED_KEY, '1');
      setShow(true);
      router.replace('/');
      return;
    }
    if (sessionStorage.getItem(ACCOUNT_DELETED_KEY) === '1') {
      sessionStorage.removeItem(ACCOUNT_DELETED_KEY);
      setShow(true);
    }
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
