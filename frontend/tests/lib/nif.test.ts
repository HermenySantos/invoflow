import { describe, expect, it } from 'vitest';
import { isValidPortugueseNif, portugueseNifDigits, shownPortugueseNif } from '@/lib/nif';

describe('Portuguese NIF checksum', () => {
  it('accepts 999999990 and a labelled issuer NIF', () => {
    expect(isValidPortugueseNif('999999990')).toBe(true);
    expect(isValidPortugueseNif('NIF 999999990')).toBe(true);
    expect(portugueseNifDigits('NIF: 999999990')).toBe('999999990');
    expect(isValidPortugueseNif('123456002')).toBe(true);
    expect(isValidPortugueseNif('450000001')).toBe(true);
    expect(portugueseNifDigits('450000001')).toBe('450000001');
  });

  it('rejects a 9-digit number whose check digit fails', () => {
    expect(isValidPortugueseNif('123456780')).toBe(false);
    expect(isValidPortugueseNif('12345678')).toBe(false);
    expect(isValidPortugueseNif('000000000')).toBe(false);
    expect(isValidPortugueseNif('400000000')).toBe(false);
    expect(portugueseNifDigits('123456780')).toBeNull();
    expect(shownPortugueseNif('123456780')).toEqual({ digits: '123456780', verified: false });
    expect(shownPortugueseNif('999999990')).toEqual({ digits: '999999990', verified: true });
  });
});
