import { useCallback, useEffect, useState } from 'react';

/** The longest backend window (per minute), used when a 429 carries no wait at all. */
export const RATE_LIMIT_FALLBACK_SECONDS = 60;

const DETAIL_WAIT = /Aguarde (\d+) s/;
const DETAIL_SECONDS = /Aguarde (\d+) segundos?/;
const DETAIL_MINUTES = /Aguarde (\d+) minutos?/;

/**
 * Seconds the UI may claim for a real wait of `seconds`.
 * Under a minute the claim is the next whole second. From one minute up it is the
 * next whole minute, so the claim is never shorter than the real wait (61s → 120s).
 */
export function statedWaitSeconds(seconds: number): number {
  if (!Number.isFinite(seconds) || seconds <= 0) return seconds;
  const whole = Math.ceil(seconds);
  if (whole < 60) return whole;
  return Math.ceil(whole / 60) * 60;
}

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
 * Seconds to wait before retrying a rate-limited request, or null when `err` is not a 429.
 * Reads `retryAfter` (the Retry-After header), then "Aguarde N segundo(s)", "Aguarde N minuto(s)", or "Aguarde N s".
 */
export function rateLimitWait(err: unknown): number | null {
  if (typeof err !== 'object' || err === null) return null;
  const { status, retryAfter, message } = err as { status?: unknown; retryAfter?: unknown; message?: unknown };
  if (status !== 429) return null;
  if (typeof retryAfter === 'number' && Number.isFinite(retryAfter) && retryAfter > 0) {
    return statedWaitSeconds(retryAfter);
  }
  if (typeof message === 'string') {
    const spelled = DETAIL_SECONDS.exec(message)?.[1];
    if (spelled && Number(spelled) > 0) return statedWaitSeconds(Number(spelled));
    const minutes = DETAIL_MINUTES.exec(message)?.[1];
    if (minutes && Number(minutes) > 0) return statedWaitSeconds(Number(minutes) * 60);
    const seconds = DETAIL_WAIT.exec(message)?.[1];
    if (seconds && Number(seconds) > 0) return statedWaitSeconds(Number(seconds));
  }
  return RATE_LIMIT_FALLBACK_SECONDS;
}

/**
 * A wait that ticks down once a second. `message` is fixed when the wait starts, so a role="status"
 * node showing it is announced once; only `seconds` (shown on the button, outside any live region) ticks.
 * Both clear at 0.
 */
export function useRetryCountdown() {
  const [wait, setWait] = useState<{ seconds: number; message: string } | null>(null);

  const active = wait !== null;
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => {
      setWait((current) => (current && current.seconds > 1 ? { ...current, seconds: current.seconds - 1 } : null));
    }, 1000);
    return () => clearInterval(timer);
  }, [active]);

  const start = useCallback((seconds: number, message: string) => {
    setWait({ seconds, message });
  }, []);

  /** Ends the wait early (the text it showed no longer applies, e.g. the file was cancelled). */
  const clear = useCallback(() => setWait(null), []);

  return { seconds: wait?.seconds ?? null, message: wait?.message ?? null, start, clear };
}
