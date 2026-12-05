import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { RateLimitButtonText } from '@/components/RateLimitButtonText';
import { RATE_LIMIT_BUTTON_LABEL } from '@/lib/rateLimitCopy';
import { visibleText } from '../softDisabled';

describe('RateLimitButtonText', () => {
  it('names the button with the plain label and no countdown', () => {
    expect(RATE_LIMIT_BUTTON_LABEL).toBe('Tentar de novo');
    const { rerender } = render(
      <button type="button" aria-disabled="true">
        <RateLimitButtonText />
      </button>,
    );
    const button = screen.getByRole('button');
    rerender(
      <button type="button" aria-disabled="true">
        <RateLimitButtonText />
      </button>,
    );
    expect(screen.getByRole('button')).toBe(button);
    expect(button).toHaveAccessibleName('Tentar de novo');
    expect(visibleText(button)).toBe('Tentar de novo');
    expect(visibleText(button)).not.toMatch(/\d|em \d|s\b/);
    expect(button.querySelector('[aria-label]')).toBeNull();
  });

  it('renders one flex item, so a gap-* button keeps a single label', () => {
    render(
      <button type="button" className="gap-2">
        <RateLimitButtonText />
      </button>,
    );
    expect(screen.getByRole('button').children).toHaveLength(1);
  });
});
