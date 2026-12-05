import { RATE_LIMIT_BUTTON_TEXT } from '@/lib/rateLimitCopy';

/**
 * Label of a button during a 429 wait. Plain "Tentar de novo": the sentence above
 * the button carries the time, and this name does not tick.
 */
export function RateLimitButtonText() {
  return <span>{RATE_LIMIT_BUTTON_TEXT}</span>;
}
