import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { RateLimitNotice } from '@/components/RateLimitNotice';
import { rateLimitPhrase } from '@/lib/rateLimitCopy';
import { expectEmptyRegion, expectRegionSays, getRateLimitRegion } from '../rateLimitRegion';

describe('RateLimitNotice live region', () => {
  it('renders an empty, mounted status region when there is no wait', () => {
    render(<RateLimitNotice seconds={null} />);
    expectEmptyRegion(getRateLimitRegion());
    expect(screen.queryByTestId('rate-limit-notice')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rate-limit-countdown')).not.toBeInTheDocument();
  });

  it('puts the sentence into the same region node, then empties it again, without remounting', () => {
    const { rerender } = render(<RateLimitNotice seconds={null} className="mt-3" />);
    const region = getRateLimitRegion();

    rerender(<RateLimitNotice seconds={30} className="mt-3" />);
    expect(getRateLimitRegion()).toBe(region);
    expectRegionSays(region, rateLimitPhrase(30));
    const box = screen.getByTestId('rate-limit-notice');
    expect(region).toContainElement(box);
    expect(box).not.toHaveAttribute('role');
    expect(box).toHaveClass('mt-3');
    expect(region).not.toHaveClass('mt-3');
    expect(box).toHaveTextContent('Pode tentar novamente daqui a 30 segundos.');
    expect(box.textContent).not.toContain('Demasiados pedidos');
    expect(screen.queryByTestId('rate-limit-countdown')).not.toBeInTheDocument();

    rerender(<RateLimitNotice seconds={null} className="mt-3" />);
    expect(getRateLimitRegion()).toBe(region);
    expectEmptyRegion(region);
  });

  it('drops any parent space-y margin while empty (jsdom has no layout; real-browser heights checked in the PR)', () => {
    render(<RateLimitNotice seconds={null} />);
    expect(getRateLimitRegion()).toHaveClass('empty:!my-0');
  });

  it('does not rewrite the live region on every second of a countdown', () => {
    const { rerender } = render(<RateLimitNotice seconds={3} />);
    const region = getRateLimitRegion();
    const notice = screen.getByTestId('rate-limit-notice');
    expectRegionSays(region, rateLimitPhrase(3));

    rerender(<RateLimitNotice seconds={2} />);
    expect(getRateLimitRegion()).toBe(region);
    expect(screen.getByTestId('rate-limit-notice')).toBe(notice);
    expect(region).toHaveTextContent(rateLimitPhrase(3));
    expect(region).not.toHaveTextContent(rateLimitPhrase(2));
    const countdown = screen.getByTestId('rate-limit-countdown');
    expect(countdown).toHaveAttribute('aria-hidden', 'true');
    expect(region).not.toContainElement(countdown);
    expect(countdown).toHaveTextContent(rateLimitPhrase(2));

    rerender(<RateLimitNotice seconds={1} />);
    expect(region).toHaveTextContent(rateLimitPhrase(3));
    expect(screen.getByTestId('rate-limit-countdown')).toHaveTextContent('Pode tentar novamente daqui a 1 segundo.');
  });

  it('recomputes minutes when the rounded minute changes, and hours from the real seconds', () => {
    const { rerender } = render(<RateLimitNotice seconds={90} />);
    const region = getRateLimitRegion();
    expectRegionSays(region, 'Pode tentar novamente daqui a 2 minutos.');

    rerender(<RateLimitNotice seconds={61} />);
    expect(region).toHaveTextContent('Pode tentar novamente daqui a 2 minutos.');
    expect(screen.queryByTestId('rate-limit-countdown')).not.toBeInTheDocument();

    rerender(<RateLimitNotice seconds={60} />);
    expectRegionSays(region, 'Pode tentar novamente daqui a 1 minuto.');

    rerender(<RateLimitNotice seconds={3601} />);
    expectRegionSays(region, 'Pode tentar novamente daqui a cerca de 1 hora.');
    expect(screen.queryByTestId('rate-limit-countdown')).not.toBeInTheDocument();

    rerender(<RateLimitNotice seconds={5400} />);
    expectRegionSays(region, 'Pode tentar novamente daqui a cerca de 2 horas.');
  });
});
