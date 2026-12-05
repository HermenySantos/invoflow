import { afterEach, describe, it, expect, vi } from 'vitest';
import { act, render, screen, fireEvent, waitFor } from '@testing-library/react';
import { AuthProvider } from '@/components/providers/AuthProvider';
import { DEMO_AUTH_KEY } from '@/lib/demoUser';
import { ACCOUNT_DELETED_TEXT, SignOutSessionButton } from '@/app/AccountDeletedNotice';

vi.mock('@/lib/api', () => ({
  api: {
    uploadFile: vi.fn(),
  },
}));

import { ScanReceipt } from '@/components/scan/ScanReceipt';
import { api } from '@/lib/api';
import { expectEmptyRegion, expectRegionSays, getRateLimitRegion } from '../../rateLimitRegion';
import { RATE_LIMIT_BUTTON_LABEL } from '@/lib/rateLimitCopy';
import { expectAvailable, expectCountingDown } from '../../softDisabled';

const FORMAT_MESSAGE =
  'Formato não suportado. Envie um JPEG, PNG, GIF, BMP, TIFF, WEBP, HEIC ou PDF.';

function chooseFile() {
  render(<ScanReceipt />);
  const input = document.querySelector(
    'input[type="file"][accept="image/*,application/pdf"]'
  ) as HTMLInputElement;
  const file = new File([new Uint8Array([1, 2, 3])], 'nota.heic', { type: 'image/heic' });
  fireEvent.change(input, { target: { files: [file] } });
  fireEvent.click(screen.getByRole('button', { name: 'Carregar' }));
}

describe('ScanReceipt upload errors', () => {
  it('shows the server format message instead of the generic failure', async () => {
    vi.mocked(api.uploadFile).mockRejectedValue({ message: FORMAT_MESSAGE, status: 415 });
    chooseFile();
    expect(await screen.findByRole('alert')).toHaveTextContent(FORMAT_MESSAGE);
    expect(screen.getAllByRole('alert')).toHaveLength(1);
    expect(screen.queryByText('O carregamento falhou. Tente outra vez.')).not.toBeInTheDocument();
  });

  it('offers to end the session when the account was deleted', async () => {
    localStorage.setItem(DEMO_AUTH_KEY, JSON.stringify({ email: 'qa@example.com', id: 'ignored' }));
    vi.mocked(api.uploadFile).mockRejectedValue({ status: 410, message: 'gone' });
    render(
      <AuthProvider>
        <ScanReceipt />
      </AuthProvider>,
    );
    const input = document.querySelector(
      'input[type="file"][accept="image/*,application/pdf"]',
    ) as HTMLInputElement;
    fireEvent.change(input, {
      target: { files: [new File([new Uint8Array([1, 2, 3])], 'nota.heic', { type: 'image/heic' })] },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Carregar' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(ACCOUNT_DELETED_TEXT);
    expect(screen.getAllByRole('alert')).toHaveLength(1);
    expect(screen.getByRole('button', { name: 'Terminar sessão' })).toBeInTheDocument();
    const upload = screen.getByRole('button', { name: 'Carregar' });
    expect(upload).toBeDisabled();
    const signOut = screen.getByRole('button', { name: 'Terminar sessão' });
    expect(document.getElementById('upload-deleted-message')).toHaveTextContent(ACCOUNT_DELETED_TEXT);
    expect(signOut).toHaveAttribute('aria-describedby', 'upload-deleted-message');
    await waitFor(() => expect(document.activeElement).toBe(signOut));
    expect(screen.queryByText('O carregamento falhou. Tente outra vez.')).not.toBeInTheDocument();

    const callsBefore = vi.mocked(api.uploadFile).mock.calls.length;
    fireEvent.change(input, {
      target: { files: [new File([new Uint8Array([4, 5, 6])], 'outra.jpg', { type: 'image/jpeg' })] },
    });
    expect(upload).toBeDisabled();
    expect(vi.mocked(api.uploadFile).mock.calls.length).toBe(callsBefore);
  });

  it('keeps the deleted-account message after Cancelar', async () => {
    localStorage.setItem(DEMO_AUTH_KEY, JSON.stringify({ email: 'qa@example.com', id: 'ignored' }));
    vi.mocked(api.uploadFile).mockRejectedValue({ status: 410, message: 'gone' });
    render(
      <AuthProvider>
        <ScanReceipt />
      </AuthProvider>,
    );
    const input = document.querySelector(
      'input[type="file"][accept="image/*,application/pdf"]',
    ) as HTMLInputElement;
    fireEvent.change(input, {
      target: { files: [new File([new Uint8Array([1])], 'nota.jpg', { type: 'image/jpeg' })] },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Carregar' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(ACCOUNT_DELETED_TEXT);
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
    const signOut = await screen.findByRole('button', { name: 'Terminar sessão' });
    expect(screen.getByRole('alert')).toHaveTextContent(ACCOUNT_DELETED_TEXT);
    expect(document.getElementById('upload-deleted-message')).toHaveTextContent(ACCOUNT_DELETED_TEXT);
    expect(signOut).toHaveAttribute('aria-describedby', 'upload-deleted-message');
    await waitFor(() => expect(document.activeElement).toBe(signOut));
  });

  it('focuses Terminar sessão on the next frame and drops the frame if it unmounts', async () => {
    const frames: FrameRequestCallback[] = [];
    const cancelled: number[] = [];
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => {
      frames.push(cb);
      return frames.length;
    });
    vi.stubGlobal('cancelAnimationFrame', (id: number) => {
      cancelled.push(id);
    });
    localStorage.setItem(DEMO_AUTH_KEY, JSON.stringify({ email: 'qa@example.com', id: 'ignored' }));
    vi.mocked(api.uploadFile).mockRejectedValue({ status: 410, message: 'gone' });
    const view = render(
      <AuthProvider>
        <ScanReceipt />
      </AuthProvider>,
    );
    const input = document.querySelector(
      'input[type="file"][accept="image/*,application/pdf"]',
    ) as HTMLInputElement;
    fireEvent.change(input, {
      target: { files: [new File([new Uint8Array([1])], 'nota.jpg', { type: 'image/jpeg' })] },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Carregar' }));
    const signOut = await screen.findByRole('button', { name: 'Terminar sessão' });
    expect(document.activeElement).not.toBe(signOut);
    const first = frames.length;
    view.unmount();
    expect(cancelled.length).toBeGreaterThan(0);
    frames[first - 1]?.(0);
    expect(document.activeElement).not.toBe(signOut);
    vi.unstubAllGlobals();
  });

  it('does not move focus when Terminar sessão is not asked to', async () => {
    render(
      <AuthProvider>
        <div>
          <button type="button">Antes</button>
          <SignOutSessionButton />
        </div>
      </AuthProvider>,
    );
    const before = screen.getByRole('button', { name: 'Antes' });
    before.focus();
    await act(async () => {
      await new Promise<void>((resolve) => {
        requestAnimationFrame(() => resolve());
      });
    });
    expect(document.activeElement).toBe(before);
  });

  it('shows the format message when the chosen file is not an image or a PDF', async () => {
    render(<ScanReceipt />);
    const input = document.querySelector(
      'input[type="file"][accept="image/*,application/pdf"]',
    ) as HTMLInputElement;
    fireEvent.change(input, {
      target: { files: [new File(['nota'], 'nota.txt', { type: 'text/plain' })] },
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('Escolha uma imagem ou PDF.');
    expect(screen.getAllByRole('alert')).toHaveLength(1);
  });

  it('keeps the generic message when the upload fails for another reason', async () => {
    vi.mocked(api.uploadFile).mockRejectedValue(new Error('Failed to upload file'));
    chooseFile();
    expect(await screen.findByRole('alert')).toHaveTextContent('O carregamento falhou. Tente outra vez.');
    expect(screen.getAllByRole('alert')).toHaveLength(1);
  });
});

describe('ScanReceipt when the upload is rate limited (429)', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.mocked(api.uploadFile).mockReset();
  });

  it('keeps the file, says when to retry, counts down on the button and re-enables it at 0', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.uploadFile)
      .mockReset()
      .mockRejectedValueOnce({
        status: 429,
        message: 'Demasiados pedidos. Aguarde 30 s e tente novamente.',
        retryAfter: 3,
      })
      .mockResolvedValueOnce({} as never);
    render(<ScanReceipt />);
    const input = document.querySelector('input[type="file"][accept="image/*,application/pdf"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File([new Uint8Array([1, 2, 3])], 'nota.heic', { type: 'image/heic' })] } });
    // ARIA22 step 1: once a file is chosen (the only state that can upload), the region is there, empty.
    const regionBefore = getRateLimitRegion();
    expectEmptyRegion(regionBefore);
    const upload = screen.getByRole('button', { name: 'Carregar' });
    upload.focus();
    fireEvent.click(upload);

    const notice = await screen.findByRole('status');
    expect(notice).toBe(regionBefore);
    expect(notice).toHaveAttribute('aria-atomic', 'true');
    expectRegionSays(notice, 'Pode tentar novamente daqui a 3 segundos.');
    expect(notice).toHaveTextContent('Pode tentar novamente daqui a 3 segundos.');
    expect(notice.textContent).not.toContain('Demasiados pedidos');
    expect(notice.textContent).not.toContain('O ficheiro continua selecionado');
    expect(notice.textContent).not.toMatch(/Tente (novamente|outra vez)/i);
    expect(notice.className).not.toMatch(/red|danger/);
    expect(screen.queryByText('O carregamento falhou. Tente outra vez.')).not.toBeInTheDocument();
    // The file is still selected: its preview stays and no reselect is needed.
    expect(screen.getByRole('img', { name: 'Pré-visualização' })).toBeInTheDocument();

    const button = screen.getByRole('button', { name: RATE_LIMIT_BUTTON_LABEL });
    expect(button).toBe(upload);
    expectCountingDown(button, 3);
    expect(notice).not.toContainElement(button);
    expect(button.closest('[aria-live],[role="status"],[role="alert"]')).toBeNull();

    act(() => vi.advanceTimersByTime(1000));
    expectCountingDown(button, 2);
    expect(screen.getByRole('status')).toBe(notice);
    expect(notice).toHaveTextContent('Pode tentar novamente daqui a 3 segundos.');
    expect(screen.getByTestId('rate-limit-countdown')).toHaveTextContent('Pode tentar novamente daqui a 2 segundos.');

    act(() => vi.advanceTimersByTime(1000));
    expectCountingDown(button, 1);

    act(() => vi.advanceTimersByTime(1000));
    const again = screen.getByRole('button', { name: 'Carregar' });
    expectAvailable(again);
    expect(again).toBe(button);
    expect(document.activeElement).toBe(button);
    // The region stays mounted and empties, so nothing new is announced when the wait ends.
    expect(screen.getByRole('status')).toBe(regionBefore);
    expectEmptyRegion(regionBefore);

    fireEvent.click(again);
    await waitFor(() => expect(api.uploadFile).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.uploadFile).mock.calls[1][0]).toBe(vi.mocked(api.uploadFile).mock.calls[0][0]);
  });
});

describe('ScanReceipt keeps one 429 region on /scan (ARIA22, QA S-1)', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.mocked(api.uploadFile).mockReset();
  });

  function pick(name: string) {
    const input = document.querySelector('input[type="file"][accept="image/*,application/pdf"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File([new Uint8Array([1, 2, 3])], name, { type: 'image/heic' })] } });
  }

  it('has the empty region on the start screen, before any file is chosen', () => {
    render(<ScanReceipt />);
    expect(screen.getByRole('button', { name: /Fotografar/ })).toBeInTheDocument();
    expectEmptyRegion(getRateLimitRegion());
  });

  it('keeps the same region through Cancel and a new file during a wait, with no stale wait text', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.uploadFile)
      .mockReset()
      .mockRejectedValueOnce({ status: 429, message: 'Demasiados pedidos. Aguarde 30 s e tente novamente.', retryAfter: 5 })
      .mockRejectedValueOnce({ status: 429, message: 'Demasiados pedidos. Aguarde 30 s e tente novamente.', retryAfter: 2 });
    render(<ScanReceipt />);
    const region = getRateLimitRegion();

    pick('nota.heic');
    expect(getRateLimitRegion()).toBe(region);
    fireEvent.click(screen.getByRole('button', { name: 'Carregar' }));
    await waitFor(() => expect(region).toHaveTextContent('Pode tentar novamente daqui a 5 segundos.'));

    // Cancel during the wait: the region is not removed, and it empties (nothing new to announce).
    act(() => vi.advanceTimersByTime(1000));
    fireEvent.click(screen.getByRole('button', { name: /Cancelar/ }));
    expect(getRateLimitRegion()).toBe(region);
    expectEmptyRegion(region);

    // A new file: still the same node, still empty; the old "dentro de 5 s" does not come back.
    pick('outra.heic');
    expect(getRateLimitRegion()).toBe(region);
    expectEmptyRegion(region);
    const upload = screen.getByRole('button', { name: 'Carregar' });
    expect(upload).toBeEnabled();

    // The next 429 lands in the region that was already there.
    fireEvent.click(upload);
    await waitFor(() => expect(region).toHaveTextContent('Pode tentar novamente daqui a 2 segundos.'));
    expect(getRateLimitRegion()).toBe(region);
    expectRegionSays(region, 'Pode tentar novamente daqui a 2 segundos.');
  });
});

describe('ScanReceipt after a file is chosen', () => {
  it('says to press Carregar, instead of starting the upload on its own', () => {
    render(<ScanReceipt />);
    const input = document.querySelector('input[type="file"][accept="image/*,application/pdf"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File([new Uint8Array([1])], 'nota.png', { type: 'image/png' })] } });
    const hint = screen.getByText('O ficheiro está selecionado. Carregue em «Carregar» para o enviar.');
    const upload = screen.getByRole('button', { name: 'Carregar' });
    expect(upload).toHaveAccessibleDescription(hint.textContent);
    expect(document.activeElement).toBe(upload);
    expect(api.uploadFile).not.toHaveBeenCalled();
  });
});

describe('ScanReceipt on a phone', () => {
  it('opens the rear camera from "Fotografar" and the file picker from the other button', () => {
    render(<ScanReceipt />);
    const [camera, files] = Array.from(document.querySelectorAll('input[type="file"]')) as HTMLInputElement[];
    expect(camera).toHaveAttribute('capture', 'environment');
    expect(camera).toHaveAttribute('accept', 'image/*');
    // No capture here, so Android offers the gallery and PDFs from Files.
    expect(files).not.toHaveAttribute('capture');
    expect(files).toHaveAttribute('accept', 'image/*,application/pdf');

    const cameraClick = vi.spyOn(camera, 'click');
    const filesClick = vi.spyOn(files, 'click');
    fireEvent.click(screen.getByRole('button', { name: /Fotografar/ }));
    expect(cameraClick).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: /Carregar PDF ou foto/ }));
    expect(filesClick).toHaveBeenCalledTimes(1);
  });
});
describe('ScanReceipt on a short screen', () => {
  it('lays the camera tile out as a row below 500 px of height, so a phone in landscape shows all of it', () => {
    render(<ScanReceipt />);
    const tile = screen.getByRole('button', { name: /Fotografar/ });
    expect(tile).toHaveClass('flex-col', 'p-8', '[@media(max-height:500px)]:flex-row', '[@media(max-height:500px)]:p-4');
    expect(tile.firstElementChild).toHaveClass('w-20', 'h-20', '[@media(max-height:500px)]:w-12', '[@media(max-height:500px)]:h-12');
  });
});
