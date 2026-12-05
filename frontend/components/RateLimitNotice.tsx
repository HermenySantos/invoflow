import { useEffect, useState } from 'react';
import { Clock } from 'lucide-react';
import { clsx } from 'clsx';
import {
  rateLimitPhrase,
  rateLimitSizerPhrases,
  rateLimitUnit,
  type RateLimitLang,
  type RateLimitUnit,
} from '@/lib/rateLimitCopy';

/**
 * A 429 is a short wait, not a failure. The visible sentence is aria-hidden and
 * can change every second. The polite region changes only when the unit changes
 * (seconds, minutes, hours), and at most once every 10s of the countdown, so a
 * reader is not told a new number every second or every minute.
 *
 * The box reserves the tallest line of this wait (invisible sizers in one grid
 * cell) and keeps that height after the lock ends, until the next user action.
 */
const BOX =
  'flex items-start gap-2 rounded-lg border border-[var(--ff-border)] bg-[var(--ff-surface)] p-3';

const ANNOUNCE_GAP_SECONDS = 10;

export function RateLimitNotice({
  seconds,
  className,
  lang = 'pt',
}: {
  seconds: number | null;
  className?: string;
  lang?: RateLimitLang;
}) {
  const [anchor, setAnchor] = useState<number | null>(null);
  const [announced, setAnnounced] = useState('');
  const [mark, setMark] = useState<{ unit: RateLimitUnit; at: number } | null>(null);

  if (seconds != null && (anchor == null || seconds > anchor)) {
    setAnchor(seconds);
  }

  // Chosen during render, in the same commit as the visible line. An effect
  // would leave the region empty for a frame, which a busy runner asserts on
  // and a screen reader can announce as silence.
  if (seconds == null) {
    if (announced !== '' || mark !== null) {
      setAnnounced('');
      setMark(null);
    }
  } else {
    const unit = rateLimitUnit(seconds);
    const fresh = mark != null && seconds > mark.at ? null : mark;
    const suppress =
      fresh != null && (fresh.unit === unit || fresh.at - seconds < ANNOUNCE_GAP_SECONDS);
    if (suppress && fresh != null) {
      const held = rateLimitPhrase(fresh.at, lang);
      if (announced !== held) setAnnounced(held);
    } else {
      const next = rateLimitPhrase(seconds, lang);
      if (announced !== next || mark?.unit !== unit || mark?.at !== seconds) {
        setMark({ unit, at: seconds });
        setAnnounced(next);
      }
    }
  }

  useEffect(() => {
    if (seconds != null || anchor == null) return;
    const dismiss = () => setAnchor(null);
    window.addEventListener('pointerdown', dismiss, true);
    window.addEventListener('click', dismiss, true);
    window.addEventListener('keydown', dismiss, true);
    return () => {
      window.removeEventListener('pointerdown', dismiss, true);
      window.removeEventListener('click', dismiss, true);
      window.removeEventListener('keydown', dismiss, true);
    };
  }, [seconds, anchor]);

  const visual = seconds != null ? rateLimitPhrase(seconds, lang) : '';
  const sizers = anchor != null ? rateLimitSizerPhrases(anchor, lang) : [];

  return (
    <>
      <div
        role="status"
        aria-atomic="true"
        data-testid="rate-limit-region"
        className="sr-only empty:!my-0"
      >
        {announced}
      </div>
      {anchor != null ? (
        <div data-testid="rate-limit-notice" className={clsx(BOX, className)}>
          <Clock className="mt-0.5 h-5 w-5 flex-shrink-0 text-[var(--ff-text-muted)]" aria-hidden="true" />
          <div className="grid min-w-0 flex-1">
            {sizers.map((phrase) => (
              <p key={phrase} className="invisible col-start-1 row-start-1 text-sm" aria-hidden="true">
                {phrase}
              </p>
            ))}
            <p
              className="col-start-1 row-start-1 text-sm text-[var(--ff-text)]"
              aria-hidden="true"
              data-testid="rate-limit-countdown"
            >
              {visual}
            </p>
          </div>
        </div>
      ) : null}
    </>
  );
}
