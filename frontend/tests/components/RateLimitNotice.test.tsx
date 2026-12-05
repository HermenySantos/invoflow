import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { RateLimitNotice } from '@/components/RateLimitNotice';
import { rateLimitPhrase, rateLimitSizerPhrases } from '@/lib/rateLimitCopy';
import { expectEmptyRegion, expectRegionSays, getRateLimitRegion } from '../rateLimitRegion';

function countdownText(): string {
  return document.querySelector('[data-testid="rate-limit-countdown"]')?.textContent ?? '';
}

describe('RateLimitNotice live region', () => {
  it('renders an empty, mounted status region when there is no wait', () => {
    render(<RateLimitNotice seconds={null} />);
    expectEmptyRegion(getRateLimitRegion());
    expect(screen.queryByTestId('rate-limit-notice')).not.toBeInTheDocument();
  });

  it('reserves every line of the wait in one grid cell and keeps that box until a click', () => {
    const { rerender } = render(<RateLimitNotice seconds={null} className="mt-3" />);
    const region = getRateLimitRegion();
    rerender(<RateLimitNotice seconds={62} className="mt-3" />);
    const box = screen.getByTestId('rate-limit-notice');
    expect(region).not.toContainElement(box);
    expect(box).toHaveClass('mt-3');
    expect(box.querySelector('.grid')).toBeTruthy();
    for (const phrase of rateLimitSizerPhrases(62)) {
      expect(box).toHaveTextContent(phrase);
    }
    expect(countdownText()).toBe(rateLimitPhrase(62));
    expect(document.querySelector('[data-testid="rate-limit-countdown"]')).toHaveAttribute('aria-hidden', 'true');
    expectRegionSays(region, rateLimitPhrase(62));

    rerender(<RateLimitNotice seconds={1} className="mt-3" />);
    expect(screen.getByTestId('rate-limit-notice')).toBe(box);
    expect(box).toHaveTextContent(rateLimitPhrase(59));
    expect(countdownText()).toBe(rateLimitPhrase(1));

    rerender(<RateLimitNotice seconds={null} className="mt-3" />);
    expect(screen.getByTestId('rate-limit-notice')).toBe(box);
    expectEmptyRegion(region);

    fireEvent.click(document.body);
    expect(screen.queryByTestId('rate-limit-notice')).not.toBeInTheDocument();
  });

  it('announces a unit change at most once every 10s and does not tick the region', () => {
    const { rerender } = render(<RateLimitNotice seconds={61} />);
    const region = getRateLimitRegion();
    expectRegionSays(region, 'Pode tentar novamente daqui a 2 minutos.');

    rerender(<RateLimitNotice seconds={60} />);
    expect(region).toHaveTextContent('Pode tentar novamente daqui a 2 minutos.');
    expect(countdownText()).toBe('Pode tentar novamente daqui a 1 minuto.');

    rerender(<RateLimitNotice seconds={59} />);
    expect(region).toHaveTextContent('Pode tentar novamente daqui a 2 minutos.');
    expect(countdownText()).toBe('Pode tentar novamente daqui a 59 segundos.');

    rerender(<RateLimitNotice seconds={51} />);
    expectRegionSays(region, 'Pode tentar novamente daqui a 51 segundos.');
    expect(countdownText()).toBe('Pode tentar novamente daqui a 51 segundos.');
  });

  it('keeps a 3599s lock to a handful of unit announcements', () => {
    const { rerender } = render(<RateLimitNotice seconds={3599} />);
    const region = getRateLimitRegion();
    expectRegionSays(region, 'Pode tentar novamente daqui a cerca de 1 hora.');
    rerender(<RateLimitNotice seconds={3541} />);
    expect(region).toHaveTextContent('Pode tentar novamente daqui a cerca de 1 hora.');
    rerender(<RateLimitNotice seconds={3540} />);
    expectRegionSays(region, 'Pode tentar novamente daqui a 59 minutos.');
    rerender(<RateLimitNotice seconds={60} />);
    expect(region).toHaveTextContent('Pode tentar novamente daqui a 59 minutos.');
    rerender(<RateLimitNotice seconds={59} />);
    expectRegionSays(region, 'Pode tentar novamente daqui a 59 segundos.');
  });
});
