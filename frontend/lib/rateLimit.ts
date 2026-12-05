import { useCallback, useEffect, useState } from 'react';

/** Per-minute windows, used when a 429 carries no usable wait. */
export const RATE_LIMIT_FALLBACK_SECONDS = 60;

/** Waitlist is 5/hour and account deletion is 3/hour. */
export const RATE_LIMIT_HOUR_FALLBACK_SECONDS = 3600;

/** Above a week the header is not a real lock. Callers use their fallback. */
export const MAX_RETRY_AFTER_SECONDS = 7 * 24 * 60 * 60;

/** A positive finite wait, or null when the value cannot be shown. */
export function sensibleRetrySeconds(value: number): number | null {
  if (!Number.isFinite(value)) return null;
  const seconds = Math.ceil(value);
  if (seconds <= 0 || seconds > MAX_RETRY_AFTER_SECONDS) return null;
  return seconds;
}

const DETAIL_WAIT = /Aguarde (\d+) s/;
const DETAIL_SECONDS = /Aguarde (\d+) segundos?/;
const DETAIL_MINUTES = /Aguarde (\d+) minutos?/;

/**
 * Seconds from a Retry-After value: delay-seconds or an HTTP-date (RFC 9110 §10.2.3).
 * Negative, NaN, non-finite and week-plus values are unusable (null). Decimals round up.
 */
export function parseRetryAfter(value: string | null | undefined, now: number = Date.now()): number | null {
  if (value == null) return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (/^[+-]?(?:\d+\.?\d*|\.\d+)$/.test(trimmed)) {
    return sensibleRetrySeconds(Number(trimmed));
  }
  const at = Date.parse(trimmed);
  if (Number.isNaN(at)) return null;
  return sensibleRetrySeconds((at - now) / 1000);
}

/**
 * Seconds the control stays locked, or null when `err` is not a 429.
 * Retry-After wins and is not rounded up to a minute: a 61s header locks for 61s
 * even when the sentence says "2 minutos". With no header, the sentence is read as written.
 */
export function rateLimitWait(err: unknown, fallback: number = RATE_LIMIT_FALLBACK_SECONDS): number | null {
  if (typeof err !== 'object' || err === null) return null;
  const { status, retryAfter, message } = err as { status?: unknown; retryAfter?: unknown; message?: unknown };
  if (status !== 429) return null;
  if (typeof retryAfter === 'number') {
    const header = sensibleRetrySeconds(retryAfter);
    if (header !== null) return header;
  }
  if (typeof message === 'string') {
    const spelled = DETAIL_SECONDS.exec(message)?.[1];
    if (spelled && Number(spelled) > 0) return Number(spelled);
    const minutes = DETAIL_MINUTES.exec(message)?.[1];
    if (minutes && Number(minutes) > 0) return Number(minutes) * 60;
    const seconds = DETAIL_WAIT.exec(message)?.[1];
    if (seconds && Number(seconds) > 0) return Number(seconds);
  }
  return sensibleRetrySeconds(fallback) ?? RATE_LIMIT_FALLBACK_SECONDS;
}

/**
 * The lock ticks down once a second from the real Retry-After and clears at 0.
 * The on-screen sentence is derived from `seconds` (see rateLimitPhrase). A seconds
 * countdown must not be written into a live region on every tick.
 */
export function useRetryCountdown() {
  const [seconds, setSeconds] = useState<number | null>(null);

  const active = seconds !== null;
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => {
      setSeconds((current) => (current !== null && current > 1 ? current - 1 : null));
    }, 1000);
    return () => clearInterval(timer);
  }, [active]);

  const start = useCallback((next: number) => {
    setSeconds(Math.max(1, Math.ceil(next)));
  }, []);

  /** Ends the wait early (the text it showed no longer applies, e.g. the file was cancelled). */
  const clear = useCallback(() => setSeconds(null), []);

  return { seconds, start, clear };
}
