import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { api } from '@/lib/api';
import {
  MAX_RETRY_AFTER_SECONDS,
  RATE_LIMIT_FALLBACK_SECONDS,
  RATE_LIMIT_HOUR_FALLBACK_SECONDS,
  parseRetryAfter,
  rateLimitWait,
  useRetryCountdown,
} from '@/lib/rateLimit';
import { rateLimitButton, rateLimitPhrase, rateLimitSaveStatus, rateLimitStatus, rateLimitUploadStatus } from '@/lib/rateLimitCopy';

const BARE_RETRY = /Tente (novamente|outra vez)/i;
const BACKEND_DETAIL = (s: number) => `Demasiados pedidos. Aguarde ${s} s e tente novamente.`;

function response(status: number, body: unknown, headers: Record<string, string> = {}) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 429 ? 'Too Many Requests' : 'OK',
    headers: new Headers({ 'content-type': 'application/json', ...headers }),
    json: () => Promise.resolve(body),
    blob: () => Promise.resolve(new Blob(['zip'])),
  };
}

const RATE_LIMITED_BODY = (s: number) => ({ detail: BACKEND_DETAIL(s), error: { code: 'RATE_LIMITED' } });

describe('rateLimitWait', () => {
  it('reads Retry-After first', () => {
    expect(rateLimitWait({ status: 429, message: BACKEND_DETAIL(10), retryAfter: 42 })).toBe(42);
  });

  it('keeps Retry-After 61 as a 61s lock while the sentence says 2 minutos', () => {
    const message = 'Demasiados pedidos. Aguarde 2 minutos e tente novamente.';
    expect(rateLimitWait({ status: 429, message, retryAfter: 61 })).toBe(61);
    expect(message).toContain('2 minutos');
    expect(rateLimitWait({ status: 429, message: BACKEND_DETAIL(61), retryAfter: 61 })).toBe(61);
    expect(rateLimitWait({ status: 429, message: BACKEND_DETAIL(61), retryAfter: null })).toBe(61);
  });

  it('falls back to "Aguarde N s" in the detail', () => {
    expect(rateLimitWait({ status: 429, message: BACKEND_DETAIL(17), retryAfter: null })).toBe(17);
  });

  it('reads minuto, minutos, segundo and segundos', () => {
    expect(
      rateLimitWait({ status: 429, message: 'Demasiados pedidos. Aguarde 1 minuto e tente novamente.', retryAfter: null }),
    ).toBe(60);
    expect(
      rateLimitWait({ status: 429, message: 'Demasiados pedidos. Aguarde 60 minutos e tente novamente.', retryAfter: null }),
    ).toBe(3600);
    expect(
      rateLimitWait({ status: 429, message: 'Demasiados pedidos. Aguarde 1 segundo e tente novamente.', retryAfter: null }),
    ).toBe(1);
    expect(
      rateLimitWait({ status: 429, message: 'Demasiados pedidos. Aguarde 42 segundos e tente novamente.', retryAfter: null }),
    ).toBe(42);
  });

  it('uses the caller window when a 429 says nothing about the wait', () => {
    expect(rateLimitWait({ status: 429, message: 'Too Many Requests', retryAfter: null })).toBe(
      RATE_LIMIT_FALLBACK_SECONDS,
    );
    expect(rateLimitWait({ status: 429, message: 'Too Many Requests', retryAfter: null }, RATE_LIMIT_HOUR_FALLBACK_SECONDS)).toBe(
      RATE_LIMIT_HOUR_FALLBACK_SECONDS,
    );
    expect(rateLimitWait({ status: 429, message: 'x', retryAfter: -3 })).toBe(RATE_LIMIT_FALLBACK_SECONDS);
    expect(rateLimitWait({ status: 429, message: 'x', retryAfter: Number.NaN })).toBe(RATE_LIMIT_FALLBACK_SECONDS);
    expect(rateLimitWait({ status: 429, message: 'x', retryAfter: MAX_RETRY_AFTER_SECONDS + 5 })).toBe(
      RATE_LIMIT_FALLBACK_SECONDS,
    );
  });

  it('is null for anything that is not a 429, even a 503 with Retry-After', () => {
    expect(rateLimitWait({ status: 503, message: 'x', retryAfter: 10 })).toBeNull();
    expect(rateLimitWait(new TypeError('Failed to fetch'))).toBeNull();
    expect(rateLimitWait(null)).toBeNull();
  });
});

describe('parseRetryAfter', () => {
  it('accepts delay-seconds and an HTTP-date', () => {
    expect(parseRetryAfter('42')).toBe(42);
    const now = Date.parse('2026-11-19T10:00:00Z');
    expect(parseRetryAfter('Thu, 19 Nov 2026 10:00:30 GMT', now)).toBe(30);
  });

  it('ignores missing, zero, negative, NaN and huge values', () => {
    expect(parseRetryAfter(null)).toBeNull();
    expect(parseRetryAfter('')).toBeNull();
    expect(parseRetryAfter('0')).toBeNull();
    expect(parseRetryAfter('-5')).toBeNull();
    expect(parseRetryAfter('NaN')).toBeNull();
    expect(parseRetryAfter('soon')).toBeNull();
    expect(parseRetryAfter(String(MAX_RETRY_AFTER_SECONDS + 1))).toBeNull();
    const now = Date.parse('2026-11-19T10:00:00Z');
    expect(parseRetryAfter('Thu, 19 Nov 2026 09:00:00 GMT', now)).toBeNull();
    expect(parseRetryAfter('61.2')).toBe(62);
  });
});

describe('429 copy', () => {
  it.each([
    [1, 'Pode tentar novamente daqui a 1 segundo.'],
    [42, 'Pode tentar novamente daqui a 42 segundos.'],
    [59, 'Pode tentar novamente daqui a 59 segundos.'],
    [60, 'Pode tentar novamente daqui a 1 minuto.'],
    [61, 'Pode tentar novamente daqui a 2 minutos.'],
    [119, 'Pode tentar novamente daqui a 2 minutos.'],
    [120, 'Pode tentar novamente daqui a 2 minutos.'],
    [121, 'Pode tentar novamente daqui a 3 minutos.'],
    [3540, 'Pode tentar novamente daqui a 59 minutos.'],
    [3541, 'Pode tentar novamente daqui a cerca de 1 hora.'],
    [3599, 'Pode tentar novamente daqui a cerca de 1 hora.'],
    [3600, 'Pode tentar novamente daqui a cerca de 1 hora.'],
    [3601, 'Pode tentar novamente daqui a cerca de 2 horas.'],
    [5399, 'Pode tentar novamente daqui a cerca de 2 horas.'],
    [5400, 'Pode tentar novamente daqui a cerca de 2 horas.'],
    [7200, 'Pode tentar novamente daqui a cerca de 2 horas.'],
    [7201, 'Pode tentar novamente daqui a cerca de 3 horas.'],
  ])('phrases %s seconds as one sentence', (seconds, expected) => {
    const text = rateLimitPhrase(seconds);
    expect(text).toBe(expected);
    expect(rateLimitStatus(seconds)).toBe(text);
    expect(rateLimitSaveStatus(seconds)).toBe(text);
    expect(rateLimitUploadStatus(seconds)).toBe(text);
    expect(text).not.toMatch(/\b\d+\s*s\b|\(s\)/);
    expect(text).not.toMatch(BARE_RETRY);
    expect(text).not.toContain('Demasiados pedidos');
    expect(text).not.toContain('60 minutos');
    expect(text.split('.').filter((part) => part.trim())).toHaveLength(1);
  });

  it('uses the same boundaries in English', () => {
    expect(rateLimitPhrase(59, 'en')).toBe('You can try again in 59 seconds.');
    expect(rateLimitPhrase(60, 'en')).toBe('You can try again in 1 minute.');
    expect(rateLimitPhrase(61, 'en')).toBe('You can try again in 2 minutes.');
    expect(rateLimitPhrase(3540, 'en')).toBe('You can try again in 59 minutes.');
    expect(rateLimitPhrase(3541, 'en')).toBe('You can try again in about 1 hour.');
    expect(rateLimitPhrase(3600, 'en')).toBe('You can try again in about 1 hour.');
    expect(rateLimitPhrase(3601, 'en')).toBe('You can try again in about 2 hours.');
    expect(rateLimitPhrase(5399, 'en')).toBe('You can try again in about 2 hours.');
    expect(rateLimitPhrase(5400, 'en')).toBe('You can try again in about 2 hours.');
    expect(rateLimitPhrase(7200, 'en')).toBe('You can try again in about 2 hours.');
    expect(rateLimitPhrase(7201, 'en')).toBe('You can try again in about 3 hours.');
  });

  it('keeps the button label plain, with the time on the sentence instead', () => {
    expect(rateLimitButton()).toBe('Tentar de novo');
    expect(rateLimitButton()).not.toMatch(/\d|s\b|\(s\)/);
  });
});

describe('useRetryCountdown', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('ticks the lock once a second from the real Retry-After and clears at 0', () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useRetryCountdown());
    act(() => result.current.start(61));
    expect(result.current.seconds).toBe(61);
    expect(rateLimitPhrase(result.current.seconds!)).toBe('Pode tentar novamente daqui a 2 minutos.');
    act(() => vi.advanceTimersByTime(1000));
    expect(result.current.seconds).toBe(60);
    expect(rateLimitPhrase(result.current.seconds!)).toBe('Pode tentar novamente daqui a 1 minuto.');
    act(() => vi.advanceTimersByTime(1000));
    expect(result.current.seconds).toBe(59);
    expect(rateLimitPhrase(result.current.seconds!)).toBe('Pode tentar novamente daqui a 59 segundos.');
    act(() => vi.advanceTimersByTime(59000));
    expect(result.current.seconds).toBeNull();
  });

  it('clear() ends the wait early and stops the ticking', () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useRetryCountdown());
    act(() => result.current.start(5));
    act(() => result.current.clear());
    expect(result.current.seconds).toBeNull();
    act(() => vi.advanceTimersByTime(3000));
    expect(result.current.seconds).toBeNull();
  });
});

describe('API client failures carry {status, message, retryAfter}', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('downloadExport throws the 429 with Retry-After instead of a bare Error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(429, RATE_LIMITED_BODY(42), { 'Retry-After': '42' })));
    const err = await api.downloadExport({ period_type: 'month', year: 2026, month: 3 }).catch((e) => e);
    expect(err).not.toBeInstanceOf(Error);
    expect(err).toEqual({ status: 429, message: BACKEND_DETAIL(42), retryAfter: 42 });
    expect(rateLimitWait(err)).toBe(42);
  });

  it('downloadExport keeps the status of other failures', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(500, 'not json')));
    await expect(api.downloadExport()).rejects.toMatchObject({ status: 500, message: 'Export failed', retryAfter: null });
  });

  it('uploadFile throws the 429 from the upload-url step', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(429, RATE_LIMITED_BODY(20), { 'Retry-After': '20' })));
    const file = new File(['x'], 'recibo.jpg', { type: 'image/jpeg' });
    await expect(api.uploadFile(file)).rejects.toMatchObject({ status: 429, retryAfter: 20 });
  });

  it('uploadFile throws the 429 from the file PUT step', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(response(200, { upload_url: '/api/files/k', storage_key: 'k', expires_in: 60 }))
      .mockResolvedValueOnce(response(429, RATE_LIMITED_BODY(9), { 'Retry-After': '9' }));
    vi.stubGlobal('fetch', fetchMock);
    const file = new File(['x'], 'recibo.jpg', { type: 'image/jpeg' });
    const err = await api.uploadFile(file).catch((e) => e);
    expect(err).toEqual({ status: 429, message: BACKEND_DETAIL(9), retryAfter: 9 });
  });

  it('request() adds retryAfter to its errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(429, RATE_LIMITED_BODY(5), { 'Retry-After': '5' })));
    await expect(api.updateDocument('d', { vendor_name: 'x' })).rejects.toEqual({
      status: 429,
      message: BACKEND_DETAIL(5),
      retryAfter: 5,
    });
  });
});
