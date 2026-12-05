import { act, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AccountDeletedNotice, ACCOUNT_DELETED_TEXT } from '@/app/AccountDeletedNotice';
import Home from '@/app/page';

const replace = vi.fn();
const search = vi.hoisted(() => ({ value: 'conta=eliminada' }));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace }),
  usePathname: () => '/',
  useSearchParams: () => new URLSearchParams(search.value),
}));

describe('account deleted notice', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('mounts the banner region on the homepage', () => {
    search.value = '';
    sessionStorage.clear();
    render(<Home />);
    const status = screen.getAllByRole('status').find((node) => node.getAttribute('data-testid') !== 'rate-limit-region');
    expect(status).toBeTruthy();
    expect(status).toHaveTextContent('');
  });

  it('mounts an empty status region before there is anything to say', () => {
    replace.mockClear();
    search.value = '';
    sessionStorage.clear();
    render(<AccountDeletedNotice />);
    const status = screen.getByRole('status');
    expect(status).toBeInTheDocument();
    expect(status).toHaveTextContent('');
  });

  it('keeps the banner up after the query is replaced', async () => {
    replace.mockClear();
    search.value = 'conta=eliminada';
    sessionStorage.setItem('invoflow-conta-eliminada', '1');
    const view = render(<AccountDeletedNotice />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(ACCOUNT_DELETED_TEXT));
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/'));
    search.value = '';
    view.rerender(<AccountDeletedNotice />);
    expect(screen.getByRole('status')).toHaveTextContent(ACCOUNT_DELETED_TEXT);
  });

  it('cleans a spoofed query without announcing a deletion', async () => {
    replace.mockClear();
    search.value = 'conta=eliminada';
    sessionStorage.clear();
    render(<AccountDeletedNotice />);
    await act(async () => {
      await new Promise<void>((resolve) => {
        requestAnimationFrame(() => resolve());
      });
    });
    expect(screen.getByRole('status')).toHaveTextContent('');
    expect(replace).toHaveBeenCalledWith('/');
  });

  it('waits a frame before writing the sentence', () => {
    replace.mockClear();
    search.value = '';
    sessionStorage.setItem('invoflow-conta-eliminada', '1');
    render(<AccountDeletedNotice />);
    expect(screen.getByRole('status')).toHaveTextContent('');
  });

  it('does not cancel the frame when the query changes', () => {
    replace.mockClear();
    search.value = 'conta=eliminada';
    sessionStorage.setItem('invoflow-conta-eliminada', '1');
    const frames = new Map<number, FrameRequestCallback>();
    let seq = 0;
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => {
      const id = ++seq;
      frames.set(id, cb);
      return id;
    });
    vi.stubGlobal('cancelAnimationFrame', (id: number) => {
      frames.delete(id);
    });
    const view = render(<AccountDeletedNotice />);
    expect(frames.size).toBe(1);
    const first = [...frames.keys()][0];
    search.value = '';
    view.rerender(<AccountDeletedNotice />);
    expect(frames.has(first)).toBe(true);
    act(() => {
      frames.get(first)?.(0);
    });
    expect(screen.getByRole('status')).toHaveTextContent(ACCOUNT_DELETED_TEXT);
  });

  it('still shows the banner after the query is gone', async () => {
    search.value = '';
    sessionStorage.setItem('invoflow-conta-eliminada', '1');
    render(<AccountDeletedNotice />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(ACCOUNT_DELETED_TEXT));
    expect(sessionStorage.getItem('invoflow-conta-eliminada')).toBeNull();
  });
});