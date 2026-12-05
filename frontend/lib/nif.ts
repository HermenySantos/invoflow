/** Portuguese NIF check digit (mod 11). 999999990 is valid. */
export function isValidPortugueseNif(value: string | null | undefined): boolean {
  const nif = (value ?? '').replace(/\D/g, '');
  if (!/^[12356789]\d{8}$/.test(nif)) return false;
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
  return (value ?? '').replace(/\D/g, '');
}
