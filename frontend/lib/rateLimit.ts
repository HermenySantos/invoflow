import { useCallback, useEffect, useState } from 'react';

/** The longest backend window (per minute), used when a 429 carries no wait at all. */
export const RATE_LIMIT_FALLBACK_SECONDS = 60;

const DETAIL_WAIT = /Aguarde (\d+) s/;
const DETAIL_SECONDS = /Aguarde (\d+) segundos?/;
const DETAIL_MINUTES = /Aguarde (\d+) minutos?/;

/** Seconds from a Retry-After value: delay-seconds or an HTTP-date (RFC 9110 §10.2.3). */
export function parseRetryAfter(value: string | null | undefined, now: number = Date.now()): number | null {
  if (!value) return null;
  const trimmed = value.trim();
  if (/^\d+$/.test(trimmed)) {
    const seconds = Number(trimmed);
    return seconds > 0 ? seconds : null;
  }
  const at = Date.parse(trimmed);
  if (Number.isNaN(at)) return null;
  const seconds = Math.ceil((at - now) / 1000);
  return seconds > 0 ? seconds : null;
}

/**
 * Seconds the control stays locked, or null when `err` is not a 429.
 * Retry-After wins and is not rounded up to a minute: a 61s header locks for 61s
 * even when the sentence says "2 minutos". With no header, the sentence is read as written.
 */
export function rateLimitWait(err: unknown): number | null {
  if (typeof err !== 'object' || err === null) return null;
  const { status, retryAfter, message } = err as { status?: unknown; retryAfter?: unknown; message?: unknown };
  if (status !== 429) return null;
  if (typeof retryAfter === 'number' && Number.isFinite(retryAfter) && retryAfter > 0) {
    return Math.ceil(retryAfter);
  }
  if (typeof message === 'string') {
    const spelled = DETAIL_SECONDS.exec(message)?.[1];
    if (spelled && Number(spelled) > 0) return Number(spelled);
    const minutes = DETAIL_MINUTES.exec(message)?.[1];
    if (minutes && Number(minutes) > 0) return Number(minutes) * 60;
    const seconds = DETAIL_WAIT.exec(message)?.[1];
    if (seconds && Number(seconds) > 0) return Number(seconds);
  }
  return RATE_LIMIT_FALLBACK_SECONDS;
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
