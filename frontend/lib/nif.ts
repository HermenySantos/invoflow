function nifDigits(value: string | null | undefined): string {
  return (value ?? '').replace(/\D/g, '');
}

function nifPrefixAllowed(nif: string): boolean {
  return nif.startsWith('45') || '12356789'.includes(nif[0] ?? '');
}

/** Portuguese NIF check digit (mod 11). 999999990 is valid. 45… is a non-resident prefix. */
export function isValidPortugueseNif(value: string | null | undefined): boolean {
  const nif = nifDigits(value);
  if (!/^\d{9}$/.test(nif) || !nifPrefixAllowed(nif)) return false;
  let total = 0;
  for (let index = 0; index < 8; index += 1) {
    total += Number(nif[index]) * (9 - index);
  }
  const check = 11 - (total % 11);
  const digit = check >= 10 ? 0 : check;
  return digit === Number(nif[8]);
}

export function portugueseNifDigits(value: string | null | undefined): string | null {
  if (!isValidPortugueseNif(value)) return null;
  return nifDigits(value);
}

/** A 9-digit NIF that fails the check is shown, marked as unverified. */
export function shownPortugueseNif(
  value: string | null | undefined,
): { digits: string; verified: boolean } | null {
  const nif = nifDigits(value);
  if (!/^\d{9}$/.test(nif)) return null;
  return { digits: nif, verified: isValidPortugueseNif(nif) };
}

/** Visible groups of three, and an accessible name that reads each digit. */
export function portugueseNifDisplay(
  value: string | null | undefined,
): { visible: string; label: string } | null {
  const shown = shownPortugueseNif(value);
  if (!shown) return null;
  const grouped = shown.digits.replace(/(\d{3})(?=\d)/g, '$1 ');
  const spoken = shown.digits.split('').join(' ');
  const note = shown.verified ? '' : ' (não verificado)';
  return { visible: `NIF ${grouped}${note}`, label: `NIF ${spoken}${note}` };
}
