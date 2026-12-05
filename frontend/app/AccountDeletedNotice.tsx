'use client';

import { useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';

export const ACCOUNT_DELETED_TEXT = 'A sua conta foi eliminada.';

/** Shown once after Eliminar conta, then the query is removed. */
export function AccountDeletedNotice() {
  const params = useSearchParams();
  const router = useRouter();
  const [show, setShow] = useState(false);

  useEffect(() => {
    if (params.get('conta') !== 'eliminada') return;
    setShow(true);
    router.replace('/');
  }, [params, router]);

  if (!show) return null;

  return (
    <p role="status" className="bg-[#1b4d3e] px-4 py-3 text-center text-sm text-white">
      {ACCOUNT_DELETED_TEXT}
    </p>
  );
}
