import { useState } from 'react';
import { Clock } from 'lucide-react';
import { clsx } from 'clsx';
import { rateLimitPhrase } from '@/lib/rateLimitCopy';

/**
 * A 429 is a short wait, not a failure: neutral tone, announced via role="status" (polite).
 *
 * The status region is always mounted, empty until there is a wait (W3C ARIA22). The sentence
 * is announced when it changes by the minute or the hour, and once when the wait drops under
 * 60 s. The per-second countdown is painted outside the region, so it is not re-announced
 * every second. One sentence only: callers must not also show the backend "Demasiados pedidos…".
 *
 * `className` (spacing) goes on the visible box. `empty:!my-0` drops a parent's `space-y-*`
 * margin while the region has no sentence.
 */
function announcementKey(seconds: number): string {
  if (seconds >= 3600) return `h${Math.max(1, Math.round(seconds / 3600))}`;
  if (seconds >= 60) return `m${Math.ceil(seconds / 60)}`;
  return 's';
}

function useAnnouncedPhrase(seconds: number | null): string | null {
  const [captured, setCaptured] = useState<{ key: string; phrase: string } | null>(null);
  if (seconds == null) {
    if (captured !== null) setCaptured(null);
    return null;
  }
  const key = announcementKey(seconds);
  if (captured?.key !== key) {
    const next = { key, phrase: rateLimitPhrase(seconds) };
    setCaptured(next);
    return next.phrase;
  }
  return captured.phrase;
}

const BOX =
  'flex items-start gap-2 rounded-lg border border-[var(--ff-border)] bg-[var(--ff-surface)] p-3';

export function RateLimitNotice({ seconds, className }: { seconds: number | null; className?: string }) {
  const announced = useAnnouncedPhrase(seconds);
  const visual = seconds != null ? rateLimitPhrase(seconds) : null;
  const ticking = visual != null && visual !== announced;

  return (
    <>
      <div
        role="status"
        aria-atomic="true"
        data-testid="rate-limit-region"
        className={clsx('empty:!my-0', ticking && 'sr-only')}
      >
        {announced ? (
          <div data-testid="rate-limit-notice" className={clsx(BOX, className, ticking && 'sr-only')}>
            <Clock className="mt-0.5 h-5 w-5 flex-shrink-0 text-[var(--ff-text-muted)]" aria-hidden="true" />
            <p className="text-sm text-[var(--ff-text)]">{announced}</p>
          </div>
        ) : null}
      </div>
      {ticking && visual ? (
        <div aria-hidden="true" data-testid="rate-limit-countdown" className={clsx(BOX, className)}>
          <Clock className="mt-0.5 h-5 w-5 flex-shrink-0 text-[var(--ff-text-muted)]" aria-hidden="true" />
          <p className="text-sm text-[var(--ff-text)]">{visual}</p>
        </div>
      ) : null}
    </>
  );
}
