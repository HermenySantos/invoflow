import { expect } from 'vitest';
import { RATE_LIMIT_BUTTON_LABEL, rateLimitPhrase } from '@/lib/rateLimitCopy';

/**
 * Unavailable for a moment (request in flight, 429 wait) and focus survived the change (QA P-1, W-15).
 * Callers focus the button BEFORE the state change; this only reads document.activeElement.
 * A `disabled` button fails here: it cannot hold focus.
 */
export function expectHeld(button: HTMLElement) {
  expect(button).toHaveAttribute('aria-disabled', 'true');
  expect(button).not.toHaveAttribute('disabled');
  expect(document.activeElement).toBe(button);
}

/** Text drawn on screen: everything except sr-only (aria-hidden text is still painted). */
export function visibleText(el: HTMLElement): string {
  const copy = el.cloneNode(true) as HTMLElement;
  copy.querySelectorAll('.sr-only').forEach((n) => n.remove());
  return copy.textContent ?? '';
}

/** Visible text that is also exposed to assistive tech: the "label" WCAG 2.5.3 wants inside the name. */
function visibleLabel(el: HTMLElement): string {
  const copy = el.cloneNode(true) as HTMLElement;
  copy.querySelectorAll('.sr-only, [aria-hidden="true"]').forEach((n) => n.remove());
  return (copy.textContent ?? '').trim();
}

/** The sentence a sighted user reads: the ticking line when it has left the live region, otherwise the notice. */
export function visibleRateLimitLine(): string {
  const countdown = document.querySelector<HTMLElement>('[data-testid="rate-limit-countdown"]');
  const notice = document.querySelector<HTMLElement>('[data-testid="rate-limit-notice"]');
  const node = countdown ?? notice;
  return (node?.textContent ?? '').replace(/\s+/g, ' ').trim();
}

/**
 * Held during a 429 wait. The button is the plain label "Tentar de novo" (no ticking seconds).
 * The sentence above it carries the time. The name comes from content, never aria-label.
 */
export function expectCountingDown(button: HTMLElement, seconds: number) {
  expectHeld(button);
  expect(button).toHaveAccessibleName(RATE_LIMIT_BUTTON_LABEL);
  expect(button).toHaveAccessibleName('Tentar de novo');
  expect(button).not.toHaveAttribute('aria-label');
  expect(button).not.toHaveAttribute('aria-labelledby');
  expect(button.querySelector('[aria-label],[aria-labelledby]')).toBeNull();
  expect(visibleText(button)).toBe('Tentar de novo');
  expect(visibleText(button)).not.toMatch(/\d/);
  expect(visibleLabel(button)).toBe('Tentar de novo');
  expect(visibleRateLimitLine()).toBe(rateLimitPhrase(seconds));
  expect(visibleRateLimitLine()).not.toMatch(/\b\d+\s*s\b|\(s\)/);
}

/** Usable again: neither disabled nor aria-disabled. */
export function expectAvailable(button: HTMLElement) {
  expect(button).toBeEnabled();
  expect(button).not.toHaveAttribute('aria-disabled');
}
