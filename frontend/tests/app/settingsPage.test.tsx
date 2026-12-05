import { readFileSync } from 'node:fs';
import path from 'node:path';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import SettingsPage from '@/app/settings/page';
import { DELETE_ACCOUNT_BODY, DeleteAccountSheet, isDeleteConfirmed } from '@/components/settings/DeleteAccountSheet';
import { AuthProvider } from '@/components/providers/AuthProvider';
import { DEMO_AUTH_KEY } from '@/lib/demoUser';
import { hardNavigate } from '@/lib/navigate';
import { expectEmptyRegion, expectRegionSays, getRateLimitRegion } from '../rateLimitRegion';
import { RATE_LIMIT_BUTTON_LABEL } from '@/lib/rateLimitCopy';
import { expectAvailable, expectCountingDown, expectHeld } from '../softDisabled';

const replace = vi.fn();
const push = vi.fn();

vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace, push }),
  usePathname: () => '/settings',
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock('@clerk/nextjs', () => ({
  useUser: () => ({ user: null, isLoaded: true, isSignedIn: false }),
  useClerk: () => ({ signOut: vi.fn() }),
}));

vi.mock('@/lib/navigate', () => ({ hardNavigate: vi.fn() }));

const signInDemo = () =>
  localStorage.setItem(DEMO_AUTH_KEY, JSON.stringify({ id: 'demo-ana', email: 'ana@empresa.pt' }));

const renderSettings = () =>
  render(
    <AuthProvider>
      <SettingsPage />
    </AuthProvider>,
  );

describe('/settings', () => {
  beforeEach(() => {
    replace.mockClear();
    push.mockClear();
    vi.mocked(hardNavigate).mockClear();
  });

  afterEach(() => {
    localStorage.removeItem(DEMO_AUTH_KEY);
    vi.unstubAllEnvs();
  });

  it('shows the Conta eyebrow, the Definições title and the read-only email, without an empty name row', async () => {
    signInDemo();
    renderSettings();

    expect(await screen.findByRole('heading', { level: 1, name: 'Definições' })).toBeInTheDocument();
    expect(screen.getByText('Conta', { selector: 'header p' })).toBeInTheDocument();
    expect(screen.getByText('Email')).toBeInTheDocument();
    expect(screen.getByText('ana@empresa.pt')).toBeInTheDocument();
    expect(screen.queryByText('Nome')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: 'Zona de perigo' })).toHaveClass('text-sm', 'font-semibold');
    const feedback = screen.getByRole('link', { name: 'Enviar comentários' });
    expect(feedback).toHaveAttribute(
      'href',
      'mailto:contacto@invoflow.pt?subject=Feedback%20Invoflow',
    );
    expect(feedback.className).toContain('focus-visible:ring-[#143D32]');
    expect(screen.getByText('contacto@invoflow.pt')).toBeInTheDocument();
  });

  it('links bottom-nav Conta to /settings, with no header avatar link and no Sair button', async () => {
    signInDemo();
    renderSettings();

    expect(within(await screen.findByRole('banner')).queryByRole('link', { name: 'Conta' })).not.toBeInTheDocument();
    const account = screen.getAllByRole('link', { name: 'Conta' }).find((link) => link.closest('nav')?.className.includes('border-t'));
    expect(account).toHaveAttribute('href', '/settings');
    expect(account).toHaveAttribute('aria-current', 'page');
    expect(screen.queryByRole('button', { name: 'Sair' })).not.toBeInTheDocument();
  });

  it('asks before signing out, and on Terminar clears the session and goes to /', async () => {
    signInDemo();
    renderSettings();

    const trigger = await screen.findByRole('button', { name: 'Terminar sessão' });
    expect(trigger).toHaveClass('min-h-11');
    fireEvent.click(trigger);

    const dialog = screen.getByRole('alertdialog', { name: 'Terminar sessão?' });
    expect(dialog).toHaveAccessibleDescription('Vai sair desta conta neste dispositivo.');
    const terminar = screen.getByRole('button', { name: 'Terminar' });
    expect(terminar).toHaveClass('btn-accent-outline');
    expect(terminar).not.toHaveClass('btn-danger');

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    expect(localStorage.getItem(DEMO_AUTH_KEY)).not.toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Terminar sessão' }));
    fireEvent.click(screen.getByRole('button', { name: 'Terminar' }));
    expect(localStorage.getItem(DEMO_AUTH_KEY)).toBeNull();
    expect(hardNavigate).toHaveBeenCalledWith('/');
  });

  it('keeps the export disabled with “Disponível em breve” when NEXT_PUBLIC_ACCOUNT_EXPORT=0', async () => {
    vi.stubEnv('NEXT_PUBLIC_ACCOUNT_EXPORT', '0');
    signInDemo();
    renderSettings();

    const exportButton = await screen.findByRole('button', { name: 'Exportar os meus dados' });
    expect(exportButton).toBeDisabled();
    expect(exportButton).toHaveAccessibleDescription('Disponível em breve');
    const before = vi.mocked(global.fetch).mock.calls.length;
    fireEvent.click(exportButton);
    expect(vi.mocked(global.fetch).mock.calls.length).toBe(before);
  });

  it('keeps account deletion on step 1 unless NEXT_PUBLIC_ACCOUNT_DELETE=1', async () => {
    vi.stubEnv('NEXT_PUBLIC_ACCOUNT_DELETE', '');
    signInDemo();
    renderSettings();

    const trigger = await screen.findByRole('button', { name: 'Eliminar conta' });
    expect(trigger).toHaveClass('btn-ghost-danger', 'min-h-11');
    fireEvent.click(trigger);

    const dialog = screen.getByRole('alertdialog', { name: 'Eliminar a conta?' });
    expect(DELETE_ACCOUNT_BODY).toBe(
      'Eliminar a conta apaga os documentos, os ficheiros guardados e os dados desta conta. Esta ação não pode ser anulada.',
    );
    expect(dialog).toHaveAccessibleDescription(DELETE_ACCOUNT_BODY);
    const continuar = screen.getByRole('button', { name: 'Continuar' });
    expect(continuar).toBeDisabled();
    expect(continuar).toHaveAccessibleDescription('A eliminação de conta ainda não está disponível.');
    expect(screen.queryByLabelText('Escreva ELIMINAR para confirmar')).not.toBeInTheDocument();
  });

  it('with NEXT_PUBLIC_ACCOUNT_DELETE=1, confirms ELIMINAR and sends DELETE /api/account', async () => {
    vi.stubEnv('NEXT_PUBLIC_ACCOUNT_DELETE', '1');
    vi.mocked(global.fetch).mockResolvedValue(new Response(null, { status: 204 }));
    signInDemo();
    renderSettings();

    fireEvent.click(await screen.findByRole('button', { name: 'Eliminar conta' }));
    fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));
    fireEvent.change(screen.getByLabelText('Escreva ELIMINAR para confirmar'), { target: { value: 'ELIMINAR' } });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Eliminar conta' }));
    });

    expect(global.fetch).toHaveBeenCalledWith(
      '/api/account',
      expect.objectContaining({ method: 'DELETE' }),
    );
    expect(sessionStorage.getItem('invoflow-conta-eliminada')).toBe('1');
    expect(hardNavigate).toHaveBeenCalledWith('/?conta=eliminada');
  });

  it('sends a signed-out visitor to /sign-in?next=/settings', async () => {
    renderSettings();
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/sign-in?next=%2Fsettings'));
    expect(screen.queryByText('Definições')).not.toBeInTheDocument();
  });

  it('names every control and keeps the danger and accent tokens readable', async () => {
    signInDemo();
    renderSettings();
    await screen.findByRole('heading', { level: 1, name: 'Definições' });

    for (const control of [...screen.getAllByRole('button'), ...screen.getAllByRole('link')]) {
      expect(control).toHaveAccessibleName();
    }

    const css = readFileSync(path.resolve(__dirname, '../../app/globals.css'), 'utf8');
    const token = (name: string) => css.match(new RegExp(`--ff-${name}:\\s*(#[0-9a-f]{6});`))![1];
    expect(contrast(token('danger'), token('bg'))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(token('danger'), token('surface'))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(token('accent'), '#ffffff')).toBeGreaterThanOrEqual(4.5);
    expect(contrast(token('text-muted'), token('surface'))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(token('text-muted'), token('bg'))).toBeGreaterThanOrEqual(4.5);
  });
});

describe('Exportar os meus dados', () => {
  const zipResponse = () =>
    new Response(new Blob(['PK']), {
      status: 200,
      headers: { 'Content-Type': 'application/zip', 'Content-Disposition': 'attachment; filename="Invoflow_meus_dados_20261119_101500.zip"' },
    });

  let clicked: string[];
  let clickSpy: { mockRestore: () => void };

  beforeEach(() => {
    clicked = [];
    clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this.download);
    });
    vi.mocked(global.fetch).mockReset();
  });

  afterEach(() => {
    clickSpy.mockRestore();
    localStorage.removeItem(DEMO_AUTH_KEY);
    vi.unstubAllEnvs();
  });

  it('is enabled, describes the archive, and stays busy until the ZIP arrives, then downloads it', async () => {
    let resolve!: (r: Response) => void;
    vi.mocked(global.fetch).mockImplementation((url) => {
      if (String(url).includes('/documents')) {
        return Promise.resolve(
          new Response(JSON.stringify({ documents: [], total: 0, page: 1, page_size: 1, has_more: false }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        );
      }
      return new Promise<Response>((r) => (resolve = r));
    });
    signInDemo();
    renderSettings();

    const button = await screen.findByRole('button', { name: 'Exportar os meus dados' });
    expect(button).toBeEnabled();
    expect(button).toHaveAccessibleDescription(
      'Um ficheiro ZIP com os seus recibos, os dados de cada documento e o IVA das vendas que introduziu.',
    );
    expect(screen.queryByText('Disponível em breve')).not.toBeInTheDocument();

    button.focus();
    fireEvent.click(button);
    await waitFor(() => expect(button).toHaveAttribute('aria-busy', 'true'));
    expect(button.querySelector('.animate-spin')).toHaveClass('motion-reduce:animate-none', 'h-4', 'w-4');
    expectHeld(button);
    fireEvent.click(button);
    const exportCalls = vi.mocked(global.fetch).mock.calls.filter((call) => String(call[0]).includes('/api/account/export'));
    expect(exportCalls).toHaveLength(1);
    // Its own polite status, separate from (not nested in) the always-mounted 429 region.
    const busyText = screen.getByText('A preparar o ficheiro…');
    expect(busyText).toHaveClass('sr-only');
    const busyStatus = busyText.closest('[role="status"]');
    expect(busyStatus).not.toBeNull();
    expect(busyStatus).not.toHaveAttribute('data-testid', 'rate-limit-region');
    expect(getRateLimitRegion()).not.toContainElement(busyStatus as HTMLElement);
    const [url, init] = exportCalls[0];
    expect(url).toBe('/api/account/export');
    expect((init as RequestInit).headers).toEqual({ 'X-Mock-User-Id': expect.stringMatching(/^demo-/) });

    await act(async () => {
      resolve(zipResponse());
    });
    await waitFor(() => expect(button).not.toHaveAttribute('aria-busy'));
    expectAvailable(button);
    expect(clicked).toEqual(['Invoflow_meus_dados_20261119_101500.zip']);
    expect(URL.createObjectURL).toHaveBeenCalled();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('says the account was deleted when the account is already gone', async () => {
    vi.mocked(global.fetch).mockResolvedValue(new Response('{}', { status: 410 }));
    signInDemo();
    renderSettings();

    const alert = await screen.findByRole('alert');
    expect(screen.getAllByRole('alert')).toHaveLength(1);
    expect(alert).toHaveTextContent('A sua conta foi eliminada.');
    expect(alert).not.toHaveTextContent('Tente novamente');
    expect(screen.queryByRole('button', { name: 'Eliminar conta' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Exportar os meus dados' })).not.toBeInTheDocument();
    const signOut = screen.getAllByRole('button', { name: 'Terminar sessão' });
    expect(signOut).toHaveLength(1);
    expect(signOut[0]).toHaveAttribute('aria-describedby', 'settings-deleted-message');
    const message = document.getElementById('settings-deleted-message');
    expect(message).toHaveTextContent('A sua conta foi eliminada.');
    expect(message).not.toHaveAttribute('role', 'alert');
    expect(message?.closest('[role="alert"]')).toBe(alert);
    expect(screen.queryByRole('button', { name: 'Fechar' })).not.toBeInTheDocument();
  });

  it('keeps export, delete and sign-out hidden until the account check settles', async () => {
    let resolve!: (r: Response) => void;
    vi.mocked(global.fetch).mockReturnValue(new Promise<Response>((r) => (resolve = r)));
    signInDemo();
    renderSettings();

    expect(await screen.findByText('ana@empresa.pt')).toBeInTheDocument();
    const placeholder = document.querySelector('div.mt-4.h-11');
    expect(placeholder).not.toBeNull();
    expect(placeholder).toHaveAttribute('aria-hidden', 'true');
    expect(placeholder).not.toHaveAttribute('tabindex');
    const focused = document.activeElement;
    (placeholder as HTMLElement).focus();
    expect(document.activeElement).toBe(focused);
    expect(screen.queryByRole('button', { name: 'Exportar os meus dados' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Eliminar conta' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Terminar sessão' })).not.toBeInTheDocument();

    await act(async () => {
      resolve(
        new Response(JSON.stringify({ documents: [], total: 0, page: 1, page_size: 1, has_more: false }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      );
    });
    expect(await screen.findByRole('button', { name: 'Exportar os meus dados' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Eliminar conta' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Terminar sessão' })).toBeInTheDocument();
  });

  it('holds a button-sized slot while the account check is pending, and shows its spinner only after 300ms', async () => {
    vi.useFakeTimers();
    try {
      vi.mocked(global.fetch).mockReturnValue(new Promise(() => {}));
      signInDemo();
      renderSettings();
      await act(async () => {
        await Promise.resolve();
      });

      const account = document.getElementById('account-heading')?.closest('section');
      expect(account).toHaveAttribute('aria-busy', 'true');
      const placeholder = document.querySelector('div.mt-4.h-11');
      expect(placeholder).not.toBeNull();
      expect(placeholder).toHaveAttribute('aria-hidden', 'true');
      expect(placeholder).toHaveClass(
        'mt-4',
        'flex',
        'h-11',
        'w-full',
        'items-center',
        'justify-center',
        'rounded-md',
        'border',
        'border-[var(--ff-border)]',
      );
      const spinner = placeholder?.querySelector('.animate-spin');
      expect(spinner).not.toBeNull();
      expect(spinner).toHaveClass('h-4', 'w-4', 'text-gray-900', 'opacity-0', 'motion-reduce:animate-none');
      const loading = screen.getByText('A carregar…');
      // SR5: dropping `sr-only` leaves the text in the DOM and the role, so both have to be pinned.
      expect(loading).toHaveClass('sr-only');
      expect(loading.className).toBe('sr-only');
      expect(loading.closest('[role="status"]')).not.toBeNull();
      expect(placeholder?.contains(loading)).toBe(false);
      expect(screen.queryByRole('button', { name: 'Terminar sessão' })).not.toBeInTheDocument();

      await act(async () => {
        vi.advanceTimersByTime(299);
      });
      expect(spinner).toHaveClass('opacity-0');
      await act(async () => {
        vi.advanceTimersByTime(1);
      });
      expect(spinner).not.toHaveClass('opacity-0');
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows the normal page when the account check does not answer, and a late 410 does not replace it', async () => {
    vi.useFakeTimers();
    try {
      let finish: (response: Response) => void = () => {};
      vi.mocked(global.fetch).mockReturnValue(
        new Promise<Response>((resolve) => {
          finish = resolve;
        }),
      );
      signInDemo();
      renderSettings();
      await act(async () => {
        await Promise.resolve();
      });

      expect(screen.getByText('ana@empresa.pt')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Terminar sessão' })).not.toBeInTheDocument();
      expect(document.getElementById('account-heading')?.closest('section')).toHaveAttribute('aria-busy', 'true');

      await act(async () => {
        vi.advanceTimersByTime(7999);
      });
      expect(screen.queryByRole('button', { name: 'Terminar sessão' })).not.toBeInTheDocument();

      await act(async () => {
        vi.advanceTimersByTime(1);
      });
      expect(screen.getByRole('button', { name: 'Terminar sessão' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Exportar os meus dados' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Eliminar conta' })).toBeInTheDocument();
      expect(screen.queryByText('A sua conta foi eliminada.')).not.toBeInTheDocument();
      expect(screen.queryByText('A carregar…')).not.toBeInTheDocument();
      expect(document.getElementById('account-heading')?.closest('section')).not.toHaveAttribute('aria-busy');

      await act(async () => {
        finish(new Response('{}', { status: 410 }));
        await Promise.resolve();
      });
      expect(screen.getByRole('button', { name: 'Exportar os meus dados' })).toBeInTheDocument();
      expect(screen.queryByText('A sua conta foi eliminada.')).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('does not move focus when the account check returns 410, and the sign-out slot collapses', async () => {
    vi.mocked(global.fetch).mockResolvedValue(new Response('{}', { status: 410 }));
    signInDemo();
    renderSettings();

    const signOut = await screen.findByRole('button', { name: 'Terminar sessão' });
    await act(async () => {
      await new Promise((resolve) => requestAnimationFrame(() => resolve(undefined)));
    });
    expect(document.activeElement).not.toBe(signOut);
    expect(document.activeElement).toBe(document.body);
    expect(document.querySelector('div.mt-4.h-11')).toBeNull();
  });

  it('shows the normal page when the account check fails', async () => {
    vi.mocked(global.fetch).mockRejectedValue(new Error('offline'));
    signInDemo();
    renderSettings();

    expect(await screen.findByRole('button', { name: 'Eliminar conta' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Exportar os meus dados' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Terminar sessão' })).toBeInTheDocument();
    expect(screen.queryByText('A sua conta foi eliminada.')).not.toBeInTheDocument();
  });

  it('shows the deleted account once when the export is refused', async () => {
    vi.mocked(global.fetch).mockImplementation((url) => {
      if (String(url).includes('/documents')) {
        return Promise.resolve(
          new Response(JSON.stringify({ documents: [], total: 0, page: 1, page_size: 1, has_more: false }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        );
      }
      return Promise.resolve(new Response('{}', { status: 410 }));
    });
    signInDemo();
    renderSettings();

    const exportButton = await screen.findByRole('button', { name: 'Exportar os meus dados' });
    exportButton.focus();
    await act(async () => {
      fireEvent.click(exportButton);
    });

    const alert = await screen.findByRole('alert');
    const signOut = screen.getByRole('button', { name: 'Terminar sessão' });
    await waitFor(() => expect(document.activeElement).toBe(signOut));
    expect(screen.getAllByRole('alert')).toHaveLength(1);
    expect(alert).toHaveTextContent('A sua conta foi eliminada.');
    expect(screen.queryByRole('button', { name: 'Fechar' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Exportar os meus dados' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Eliminar conta' })).not.toBeInTheDocument();
    expect(document.querySelector('div.mt-4.h-11')).toBeNull();
  });

  it('leaves focus where the user moved it when the export returns 410', async () => {
    let finish: (response: Response) => void = () => {};
    vi.mocked(global.fetch).mockImplementation((url) => {
      if (String(url).includes('/documents')) {
        return Promise.resolve(
          new Response(JSON.stringify({ documents: [], total: 0, page: 1, page_size: 1, has_more: false }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        );
      }
      return new Promise<Response>((resolve) => {
        finish = resolve;
      });
    });
    signInDemo();
    renderSettings();

    const exportButton = await screen.findByRole('button', { name: 'Exportar os meus dados' });
    const feedback = screen.getByRole('link', { name: 'Enviar comentários' });
    fireEvent.click(exportButton);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    feedback.focus();
    expect(document.activeElement).toBe(feedback);

    await act(async () => {
      finish(new Response('{}', { status: 410 }));
      await Promise.resolve();
    });
    await screen.findByRole('alert');
    await act(async () => {
      await new Promise((resolve) => requestAnimationFrame(() => resolve(undefined)));
    });
    expect(document.activeElement).toBe(feedback);
    expect(document.activeElement).not.toBe(screen.getByRole('button', { name: 'Terminar sessão' }));
  });

  it('moves focus to Terminar sessão when the export returns 410 and focus is still on the page body', async () => {
    let finish: (response: Response) => void = () => {};
    vi.mocked(global.fetch).mockImplementation((url) => {
      if (String(url).includes('/documents')) {
        return Promise.resolve(
          new Response(JSON.stringify({ documents: [], total: 0, page: 1, page_size: 1, has_more: false }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        );
      }
      return new Promise<Response>((resolve) => {
        finish = resolve;
      });
    });
    signInDemo();
    renderSettings();

    const exportButton = await screen.findByRole('button', { name: 'Exportar os meus dados' });
    exportButton.focus();
    fireEvent.click(exportButton);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    exportButton.blur();
    expect(document.activeElement).toBe(document.body);

    await act(async () => {
      finish(new Response('{}', { status: 410 }));
      await Promise.resolve();
    });
    const signOut = await screen.findByRole('button', { name: 'Terminar sessão' });
    await waitFor(() => expect(document.activeElement).toBe(signOut));
  });

  it('moves focus to Terminar sessão when an export 410 removes Eliminar conta', async () => {
    let finish: (response: Response) => void = () => {};
    vi.mocked(global.fetch).mockImplementation((url) => {
      if (String(url).includes('/documents')) {
        return Promise.resolve(
          new Response(JSON.stringify({ documents: [], total: 0, page: 1, page_size: 1, has_more: false }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        );
      }
      return new Promise<Response>((resolve) => {
        finish = resolve;
      });
    });
    signInDemo();
    renderSettings();

    const exportButton = await screen.findByRole('button', { name: 'Exportar os meus dados' });
    const remove = screen.getByRole('button', { name: 'Eliminar conta' });
    fireEvent.click(exportButton);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    remove.focus();
    expect(document.activeElement).toBe(remove);

    await act(async () => {
      finish(new Response('{}', { status: 410 }));
      await Promise.resolve();
    });
    const signOut = await screen.findByRole('button', { name: 'Terminar sessão' });
    await waitFor(() => expect(document.activeElement).toBe(signOut));
    expect(signOut.closest('[role="alert"]')).not.toBeNull();
  });

  it('moves focus to Terminar sessão when an export 410 arrives with focus on the document element', async () => {
    let finish: (response: Response) => void = () => {};
    vi.mocked(global.fetch).mockImplementation((url) => {
      if (String(url).includes('/documents')) {
        return Promise.resolve(
          new Response(JSON.stringify({ documents: [], total: 0, page: 1, page_size: 1, has_more: false }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        );
      }
      return new Promise<Response>((resolve) => {
        finish = resolve;
      });
    });
    signInDemo();
    renderSettings();

    const exportButton = await screen.findByRole('button', { name: 'Exportar os meus dados' });
    fireEvent.click(exportButton);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    document.documentElement.tabIndex = -1;
    document.documentElement.focus();
    expect(document.activeElement).toBe(document.documentElement);

    await act(async () => {
      finish(new Response('{}', { status: 410 }));
      await Promise.resolve();
    });
    const signOut = await screen.findByRole('button', { name: 'Terminar sessão' });
    await waitFor(() => expect(document.activeElement).toBe(signOut));
  });

  async function finishExport410(focus: (exportButton: HTMLElement) => void) {
    let finish: (response: Response) => void = () => {};
    vi.mocked(global.fetch).mockImplementation((url) => {
      if (String(url).includes('/documents')) {
        return Promise.resolve(
          new Response(JSON.stringify({ documents: [], total: 0, page: 1, page_size: 1, has_more: false }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        );
      }
      return new Promise<Response>((resolve) => {
        finish = resolve;
      });
    });
    signInDemo();
    renderSettings();
    const exportButton = await screen.findByRole('button', { name: 'Exportar os meus dados' });
    fireEvent.click(exportButton);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    focus(exportButton);
    await act(async () => {
      finish(new Response('{}', { status: 410 }));
      await Promise.resolve();
    });
    const signOut = await screen.findByRole('button', { name: 'Terminar sessão' });
    await waitFor(() => expect(document.activeElement).toBe(signOut));
  }

  it('moves focus to Terminar sessão when an export 410 arrives on the export icon', async () => {
    await finishExport410((exportButton) => {
      const icon = exportButton.querySelector('svg');
      expect(icon).not.toBeNull();
      (icon as SVGElement).tabIndex = -1;
      (icon as SVGElement).focus();
      expect(document.activeElement).toBe(icon);
    });
  });

  it('moves focus from the data section when an export 410 arrives off the export button (FL3)', async () => {
    await finishExport410((exportButton) => {
      const description = document.getElementById('export-description');
      const data = document.getElementById('data-heading')?.closest('section');
      expect(description).not.toBeNull();
      expect(data?.contains(description!)).toBe(true);
      // Not inside Exportar, so the export-button check cannot move this focus.
      expect(exportButton.contains(description!)).toBe(false);
      description!.tabIndex = -1;
      description!.focus();
      expect(document.activeElement).toBe(description);
    });
  });

  it('moves focus from the account sign-out button when an export 410 arrives (FL4)', async () => {
    await finishExport410((exportButton) => {
      const accountSignOut = screen.getByRole('button', { name: 'Terminar sessão' });
      const account = document.getElementById('account-heading')?.closest('section');
      const data = document.getElementById('data-heading')?.closest('section');
      expect(account?.contains(accountSignOut)).toBe(true);
      expect(data?.contains(accountSignOut)).toBe(false);
      expect(exportButton.contains(accountSignOut)).toBe(false);
      accountSignOut.focus();
      expect(document.activeElement).toBe(accountSignOut);
    });
  });

  it('moves focus to Terminar sessão when an export 410 arrives on the danger heading', async () => {
    await finishExport410(() => {
      const heading = screen.getByRole('heading', { name: 'Zona de perigo' });
      heading.tabIndex = -1;
      heading.focus();
      expect(document.activeElement).toBe(heading);
    });
  });

  it('shows the deleted account when the check returns 410 just before the timeout', async () => {
    vi.useFakeTimers();
    try {
      let finish: (response: Response) => void = () => {};
      vi.mocked(global.fetch).mockReturnValue(
        new Promise<Response>((resolve) => {
          finish = resolve;
        }),
      );
      signInDemo();
      renderSettings();
      await act(async () => {
        await Promise.resolve();
      });
      await act(async () => {
        vi.advanceTimersByTime(7999);
      });
      expect(screen.queryByText('A sua conta foi eliminada.')).not.toBeInTheDocument();
      await act(async () => {
        finish(new Response('{}', { status: 410 }));
        await Promise.resolve();
      });
      expect(screen.getByText('A sua conta foi eliminada.')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Exportar os meus dados' })).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows an error toast when the export fails, and clears it on Fechar', async () => {
    vi.mocked(global.fetch).mockResolvedValue(new Response('{}', { status: 500 }));
    signInDemo();
    renderSettings();

    const button = await screen.findByRole('button', { name: 'Exportar os meus dados' });
    await act(async () => {
      fireEvent.click(button);
    });

    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível exportar os seus dados. Tente novamente.');
    expect(clicked).toEqual([]);
    expect(button).toBeEnabled();
    expect(button).not.toHaveAttribute('aria-busy');

    fireEvent.click(screen.getByRole('button', { name: 'Fechar' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('when rate limited, names the wait in a calm status and counts down on the button until it re-enables', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.mocked(global.fetch)
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ documents: [], total: 0, page: 1, page_size: 1, has_more: false }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        )
        .mockResolvedValueOnce(
          new Response(
            JSON.stringify({ detail: 'Demasiados pedidos. Aguarde 50 s e tente novamente.', error: { code: 'RATE_LIMITED' } }),
            { status: 429, headers: { 'Content-Type': 'application/json', 'Retry-After': '3' } },
          ),
        )
        .mockResolvedValueOnce(zipResponse());
      signInDemo();
      renderSettings();

      const exportButton = await screen.findByRole('button', { name: 'Exportar os meus dados' });
      // ARIA22 step 1: the status region is already there, empty, before any 429.
      const regionBefore = getRateLimitRegion();
      expectEmptyRegion(regionBefore);
      exportButton.focus();
      await act(async () => {
        fireEvent.click(exportButton);
      });

      const notice = await screen.findByTestId('rate-limit-notice');
      const region = getRateLimitRegion();
      expect(region).toBe(regionBefore);
      expect(region).toContainElement(notice);
      expectRegionSays(region, 'Aguarde um momento. Pode tentar de novo dentro de 3 s.');
      expect(notice).toHaveTextContent('Aguarde um momento. Pode tentar de novo dentro de 3 s.');
      expect(notice.textContent).not.toMatch(/Tente (novamente|outra vez)/i);
      expect(notice.outerHTML).not.toMatch(/red-|danger/);
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();

      const button = screen.getByRole('button', { name: RATE_LIMIT_BUTTON_LABEL });
      expect(button).toBe(exportButton);
      expectCountingDown(button, 3);
      const callsDuringWait = vi.mocked(global.fetch).mock.calls.length;
      fireEvent.click(button);
      expect(global.fetch).toHaveBeenCalledTimes(callsDuringWait);
      expect(button.closest('[aria-live],[role="status"],[role="alert"]')).toBeNull();

      // Three samples 1 s apart: the visible text ticks, the accessible name does not (UI Lead F-2).
      act(() => vi.advanceTimersByTime(1000));
      expectCountingDown(button, 2);
      act(() => vi.advanceTimersByTime(1000));
      expectCountingDown(button, 1);
      expect(screen.getByTestId('rate-limit-notice')).toBe(notice);
      expect(notice).toHaveTextContent('dentro de 3 s');

      act(() => vi.advanceTimersByTime(1000));
      const again = screen.getByRole('button', { name: 'Exportar os meus dados' });
      expectAvailable(again);
      // The same button all along, so keyboard focus never left it.
      expect(again).toBe(button);
      expect(document.activeElement).toBe(button);
      expect(screen.queryByTestId('rate-limit-notice')).not.toBeInTheDocument();
      expect(getRateLimitRegion()).toBe(regionBefore);
      expectEmptyRegion(regionBefore);

      await act(async () => {
        fireEvent.click(again);
      });
      await waitFor(() => expect(clicked).toEqual(['Invoflow_meus_dados_20261119_101500.zip']));
    } finally {
      vi.useRealTimers();
    }
  });

  it('renders the 429 status in body-text tokens with at least 4.5:1 contrast on the page and card backgrounds', () => {
    const css = readFileSync(path.resolve(__dirname, '../../app/globals.css'), 'utf8');
    const token = (name: string) => css.match(new RegExp(`--ff-${name}:\\s*(#[0-9a-f]{6});`))![1];
    expect(contrast(token('text'), token('surface'))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(token('text'), token('bg'))).toBeGreaterThanOrEqual(4.5);
  });

  it('shows the error toast when the network request throws', async () => {
    vi.mocked(global.fetch).mockRejectedValue(new TypeError('Failed to fetch'));
    signInDemo();
    renderSettings();

    const exportButton = await screen.findByRole('button', { name: 'Exportar os meus dados' });
    await act(async () => {
      fireEvent.click(exportButton);
    });

    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível exportar os seus dados. Tente novamente.');
  });
});

describe('delete account, when an API exists and NEXT_PUBLIC_ACCOUNT_DELETE=1', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('matches ELIMINAR exactly: not eliminar, not with a trailing space', () => {
    expect(isDeleteConfirmed('ELIMINAR')).toBe(true);
    expect(isDeleteConfirmed('eliminar')).toBe(false);
    expect(isDeleteConfirmed('ELIMINAR ')).toBe(false);
    expect(isDeleteConfirmed(' ELIMINAR')).toBe(false);
  });

  it('stays at step 1 with the flag off, even with an API', () => {
    vi.stubEnv('NEXT_PUBLIC_ACCOUNT_DELETE', '');
    render(<DeleteAccountSheet onClose={vi.fn()} onDelete={vi.fn()} onDeleted={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'Continuar' })).toBeDisabled();
  });

  it('sends the delete request once when Eliminar conta is pressed twice', async () => {
    vi.stubEnv('NEXT_PUBLIC_ACCOUNT_DELETE', '1');
    let release: () => void = () => {};
    const onDelete = vi.fn(() => new Promise<void>((resolve) => {
      release = resolve;
    }));
    render(<DeleteAccountSheet onClose={vi.fn()} onDelete={onDelete} onDeleted={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));
    fireEvent.change(screen.getByLabelText('Escreva ELIMINAR para confirmar'), { target: { value: 'ELIMINAR' } });
    const confirm = screen.getByRole('button', { name: 'Eliminar conta' });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(onDelete).toHaveBeenCalledTimes(1);
    release();
  });

  it('enables the danger button only for exact ELIMINAR, then reports success', async () => {
    vi.stubEnv('NEXT_PUBLIC_ACCOUNT_DELETE', '1');
    const onDelete = vi.fn().mockResolvedValue(undefined);
    const onDeleted = vi.fn();
    render(<DeleteAccountSheet onClose={vi.fn()} onDelete={onDelete} onDeleted={onDeleted} />);

    fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));
    const input = screen.getByLabelText('Escreva ELIMINAR para confirmar');
    const confirm = screen.getByRole('button', { name: 'Eliminar conta' });
    expect(confirm).toHaveClass('whitespace-nowrap', 'w-full');
    expect(confirm.parentElement).toHaveClass('flex-col');
    expect(confirm).toHaveClass('btn-danger');
    expect(confirm).toBeDisabled();

    fireEvent.change(input, { target: { value: 'eliminar' } });
    expect(confirm).toBeDisabled();
    fireEvent.change(input, { target: { value: 'ELIMINAR ' } });
    expect(confirm).toBeDisabled();
    fireEvent.submit(input.closest('form')!);
    expect(onDelete).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: 'ELIMINAR' } });
    expect(confirm).toBeEnabled();
    await act(async () => {
      fireEvent.click(confirm);
    });
    expect(onDelete).toHaveBeenCalledTimes(1);
    expect(onDeleted).toHaveBeenCalledTimes(1);
  });

  it('shows the backend detail when the erase only partly finishes', async () => {
    vi.stubEnv('NEXT_PUBLIC_ACCOUNT_DELETE', '1');
    const detail = 'Os documentos e os ficheiros foram apagados, mas a conta de acesso não. Tente novamente.';
    render(
      <DeleteAccountSheet
        onClose={vi.fn()}
        onDelete={vi.fn().mockRejectedValue({ status: 502, message: detail })}
        onDeleted={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));
    const input = screen.getByLabelText('Escreva ELIMINAR para confirmar');
    await waitFor(() => expect(document.activeElement).toBe(input));
    expect(document.getElementById('delete-account-error')).toBeInTheDocument();
    expect(screen.getByRole('alertdialog', { name: 'Eliminar a conta?' })).toHaveAccessibleDescription(DELETE_ACCOUNT_BODY);

    fireEvent.change(input, { target: { value: 'ELIMINAR' } });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Eliminar conta' }));
    });

    expect(screen.getByRole('alert')).toHaveTextContent(detail);
    expect(document.activeElement).toBe(input);
    expect(input).toHaveProperty('readOnly', false);
  });

  it('shows the partial-erase detail instead of the generic failure', async () => {
    vi.stubEnv('NEXT_PUBLIC_ACCOUNT_DELETE', '1');
    const detail = 'A eliminação ficou a meio. Tente novamente para terminar.';
    render(
      <DeleteAccountSheet
        onClose={vi.fn()}
        onDelete={vi.fn().mockRejectedValue({ status: 502, message: detail })}
        onDeleted={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));
    fireEvent.change(screen.getByLabelText('Escreva ELIMINAR para confirmar'), { target: { value: 'ELIMINAR' } });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Eliminar conta' }));
    });
    expect(screen.getByRole('alert')).toHaveTextContent(detail);
    expect(screen.getByRole('alert')).not.toHaveTextContent('Não foi possível eliminar a conta. Tente novamente.');
  });

  it('keeps the sheet open with an alert when deletion fails', async () => {
    vi.stubEnv('NEXT_PUBLIC_ACCOUNT_DELETE', '1');
    const onDeleted = vi.fn();
    render(
      <DeleteAccountSheet
        onClose={vi.fn()}
        onDelete={vi.fn().mockRejectedValue(new Error('500'))}
        onDeleted={onDeleted}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));
    fireEvent.change(screen.getByLabelText('Escreva ELIMINAR para confirmar'), { target: { value: 'ELIMINAR' } });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Eliminar conta' }));
    });

    expect(screen.getByRole('alert')).toHaveTextContent('Não foi possível eliminar a conta. Tente novamente.');
    expect(screen.getByRole('alertdialog', { name: 'Eliminar a conta?' })).toBeInTheDocument();
    expect(onDeleted).not.toHaveBeenCalled();
  });
});

function contrast(a: string, b: string) {
  const luminance = (hex: string) => {
    const [r, g, bl] = [1, 3, 5].map((i) => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
