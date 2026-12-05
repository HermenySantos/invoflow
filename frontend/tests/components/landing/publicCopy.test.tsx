import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LandingPage } from '@/components/landing/LandingPage';
import { PrivacyPage } from '@/app/privacy/PrivacyPage';

function memoryStorage(): Storage {
  const items = new Map<string, string>();
  return {
    get length() { return items.size; },
    clear: () => items.clear(),
    getItem: (key) => items.get(key) ?? null,
    key: (index) => Array.from(items.keys())[index] ?? null,
    removeItem: (key) => { items.delete(key); },
    setItem: (key, value) => { items.set(key, String(value)); },
  };
}

describe('waitlist homepage', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', memoryStorage());
    vi.stubGlobal('fetch', vi.fn());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows the email and consent form, with no price and no discount', () => {
    render(<LandingPage />);

    expect(document.documentElement.lang).toBe('pt-PT');
    expect(screen.getByRole('heading', { level: 1, name: 'Acabe com as surpresas de IVA no fim do trimestre.' })).toBeInTheDocument();
    expect(screen.getByLabelText('Email')).toBeEnabled();
    expect(screen.getByRole('checkbox')).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Avisem-me' })).toBeEnabled();
    expect(screen.queryByText('Inscrições abrem em breve.')).not.toBeInTheDocument();
    expect(screen.queryByText(/190/)).not.toBeInTheDocument();
    expect(screen.queryByText(/desconto/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Covilhã/)).not.toBeInTheDocument();
    expect(screen.queryByText(/fundador/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/piloto/i)).not.toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: 'política de privacidade' })[0]).toHaveAttribute('href', '/privacy');
    expect(screen.getByRole('link', { name: 'Privacidade' })).toHaveAttribute('href', '/privacy');
    expect(document.querySelector('a[href^="mailto:"]')).toBeNull();
    expect(screen.queryByText(/contacto@invoflow\.pt/)).not.toBeInTheDocument();
    expect(screen.queryByText(/hotmail/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/qualquer momento/)).not.toBeInTheDocument();
    expect(screen.queryByText(/escrevemos/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/sabe por email/i)).not.toBeInTheDocument();
    expect(screen.getByText(/Não há saída automática/)).toBeInTheDocument();
  });

  it('posts the email and consent to the waitlist endpoint and shows thanks', async () => {
    vi.mocked(fetch).mockResolvedValue({ ok: true, status: 200 } as Response);
    render(<LandingPage />);

    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'ana@oficina.pt' } });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'Avisem-me' }));

    expect(await screen.findByRole('heading', { name: 'Obrigado. Está na lista.' })).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledTimes(1);
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toBe('/api/waitlist');
    expect(init?.method).toBe('POST');
    expect(init?.headers).toEqual({ 'content-type': 'application/json' });
    expect(JSON.parse(String(init?.body))).toMatchObject({
      email: 'ana@oficina.pt',
      consent: true,
      extra: '',
      lang: 'pt',
    });
  });

  function fillAndSubmit(email = 'ana@oficina.pt') {
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'Avisem-me' }));
  }

  it('names an hour when the signup is rate limited', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': '3600' }),
    } as Response);
    render(<LandingPage />);
    fillAndSubmit();
    await waitFor(() =>
      expect(document.querySelector('[data-testid="rate-limit-countdown"]')).toHaveTextContent(
        'Pode tentar novamente daqui a cerca de 1 hora.',
      ),
    );
    const submit = screen.getByRole('button', { name: 'Avisem-me' });
    expect(submit).toHaveAttribute('aria-disabled', 'true');
    expect(submit).not.toBeDisabled();
    expect(screen.queryByText(/Demasiados pedidos/)).not.toBeInTheDocument();
  });

  it('uses a shorter Retry-After when the header is under an hour', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': '90' }),
    } as Response);
    render(<LandingPage />);
    fillAndSubmit();
    await waitFor(() =>
      expect(document.querySelector('[data-testid="rate-limit-countdown"]')).toHaveTextContent(
        'Pode tentar novamente daqui a 2 minutos.',
      ),
    );
    expect(screen.queryByText(/90 s/)).not.toBeInTheDocument();
  });

  it('shows minutes when the wait is at least two minutes', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': '3123' }),
    } as Response);
    render(<LandingPage />);
    fillAndSubmit();
    await waitFor(() =>
      expect(document.querySelector('[data-testid="rate-limit-countdown"]')).toHaveTextContent(
        'Pode tentar novamente daqui a 53 minutos.',
      ),
    );
    expect(screen.queryByText(/3123/)).not.toBeInTheDocument();
    expect(screen.queryByText(/uma hora/)).not.toBeInTheDocument();
  });

  it('counts a wait under a minute down outside the live region', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.mocked(fetch).mockResolvedValue({
        ok: false,
        status: 429,
        headers: new Headers({ 'Retry-After': '3' }),
      } as Response);
      render(<LandingPage />);
      fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'ana@oficina.pt' } });
      fireEvent.click(screen.getByRole('checkbox'));
      const submit = screen.getByRole('button', { name: 'Avisem-me' });
      submit.focus();
      fireEvent.click(submit);
      const phrase = 'Pode tentar novamente daqui a 3 segundos.';
      await waitFor(() => {
        expect(document.querySelector('[data-testid="rate-limit-countdown"]')).toHaveTextContent(phrase);
        expect(document.querySelector('[data-testid="rate-limit-region"]')).toHaveTextContent(phrase);
      });
      const region = document.querySelector('[data-testid="rate-limit-region"]') as HTMLElement;
      expect(screen.getByRole('button', { name: 'Avisem-me' })).toBe(submit);
      expect(submit).toHaveAttribute('aria-disabled', 'true');
      expect(submit).not.toBeDisabled();
      expect(document.activeElement).toBe(submit);
      await act(async () => {
        vi.advanceTimersByTime(1000);
      });
      expect(region).toHaveTextContent(phrase);
      const countdown = document.querySelector('[data-testid="rate-limit-countdown"]');
      expect(countdown).toHaveTextContent('Pode tentar novamente daqui a 2 segundos.');
      const line = `${region.textContent ?? ''} ${countdown?.textContent ?? ''}`;
      expect(line).not.toMatch(/\d+\s*s\b|\(s\)/);
      expect(line).not.toContain('Demasiados pedidos');
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows two minutes at 120 seconds and seconds below that', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': '120' }),
    } as Response);
    render(<LandingPage />);
    fillAndSubmit();
    await waitFor(() =>
      expect(document.querySelector('[data-testid="rate-limit-countdown"]')).toHaveTextContent(
        'Pode tentar novamente daqui a 2 minutos.',
      ),
    );
  });

  it('shows the hour sentence when the wait is a full hour or more', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': '4000' }),
    } as Response);
    render(<LandingPage />);
    fillAndSubmit();
    await waitFor(() =>
      expect(document.querySelector('[data-testid="rate-limit-countdown"]')).toHaveTextContent(
        'Pode tentar novamente daqui a cerca de 2 horas.',
      ),
    );
    expect(screen.queryByText(/4000/)).not.toBeInTheDocument();
  });

  it('shows minutes in English for the same long wait', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': '3123' }),
    } as Response);
    render(<LandingPage />);
    fireEvent.click(screen.getByRole('button', { name: 'EN' }));
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'ana@oficina.pt' } });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'Keep me posted' }));
    await waitFor(() =>
      expect(document.querySelector('[data-testid="rate-limit-countdown"]')).toHaveTextContent(
        'You can try again in 53 minutes.',
      ),
    );
    expect(screen.queryByText(/3123/)).not.toBeInTheDocument();
  });

  it('does not call a server error a rejected email', async () => {
    vi.mocked(fetch).mockResolvedValue({ ok: false, status: 500, headers: new Headers() } as Response);
    render(<LandingPage />);
    fillAndSubmit();
    expect(await screen.findByText('Não foi possível enviar. Tente outra vez daqui a pouco.')).toBeInTheDocument();
    expect(screen.queryByText('Este email não foi aceite. Verifique-o, por favor.')).not.toBeInTheDocument();
  });

  it('sends an email of 200 characters and rejects 201 before the request', async () => {
    vi.mocked(fetch).mockResolvedValue({ ok: true, status: 200 } as Response);
    const accepted = `${'a'.repeat(188)}@example.com`;
    const refused = `${'a'.repeat(189)}@example.com`;
    expect(accepted).toHaveLength(200);
    expect(refused).toHaveLength(201);

    const { unmount } = render(<LandingPage />);
    fillAndSubmit(accepted);
    expect(await screen.findByRole('heading', { name: 'Obrigado. Está na lista.' })).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledTimes(1);
    unmount();

    vi.mocked(fetch).mockClear();
    render(<LandingPage />);
    fillAndSubmit(refused);
    expect(screen.getByText('Este email não foi aceite. Verifique-o, por favor.')).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  it('does not bring old promises back in the Portuguese thank-you', async () => {
    vi.mocked(fetch).mockResolvedValue({ ok: true, status: 200 } as Response);
    render(<LandingPage />);
    fillAndSubmit();
    const thanks = await screen.findByRole('heading', { name: 'Obrigado. Está na lista.' });
    const block = thanks.parentElement as HTMLElement;
    expect(block).toHaveTextContent('O seu email ficou na lista para novidades da Invoflow.');
    expect(block).not.toHaveTextContent(/escrevemos/i);
    expect(block).not.toHaveTextContent(/sabe por email/i);
    expect(block).not.toHaveTextContent(/unsubscribe/i);
    expect(block).not.toHaveTextContent(/sai automaticamente/i);
  });

  it('does not bring old promises back in the English form or FAQ', () => {
    render(<LandingPage />);
    fireEvent.click(screen.getByRole('button', { name: 'EN' }));
    const form = document.getElementById('lista') as HTMLElement;
    const faq = document.getElementById('perguntas') as HTMLElement;
    expect(form).toHaveTextContent(/no automatic way off the list/i);
    expect(faq).toHaveTextContent(/Frequently asked questions/);
    for (const region of [form, faq]) {
      expect(region).not.toHaveTextContent(/escrevemos/i);
      expect(region).not.toHaveTextContent(/sabe por email/i);
      expect(region).not.toHaveTextContent(/unsubscribe/i);
      expect(region).not.toHaveTextContent(/we'll email/i);
      expect(region).not.toHaveTextContent(/we will email/i);
    }
  });

  it('asks for the email to be checked when the server rejects it', async () => {
    vi.mocked(fetch).mockResolvedValue({ ok: false, status: 400, headers: new Headers() } as Response);
    render(<LandingPage />);
    fillAndSubmit();
    expect(await screen.findByText('Este email não foi aceite. Verifique-o, por favor.')).toBeInTheDocument();
    expect(screen.queryByText(/daqui a pouco/)).not.toBeInTheDocument();
  });

  it('asks for the email to be checked when the body is refused', async () => {
    vi.mocked(fetch).mockResolvedValue({ ok: false, status: 413, headers: new Headers() } as Response);
    render(<LandingPage />);
    fillAndSubmit();
    expect(await screen.findByText('Este email não foi aceite. Verifique-o, por favor.')).toBeInTheDocument();
  });

  it('checks an email longer than the server accepts before sending it', () => {
    render(<LandingPage />);
    fillAndSubmit(`${'a'.repeat(80)}@${'b'.repeat(120)}.pt`);
    expect(screen.getByText('Este email não foi aceite. Verifique-o, por favor.')).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  it('keeps a short retry for a server or network failure', async () => {
    vi.mocked(fetch).mockRejectedValue(new TypeError('Failed to fetch'));
    render(<LandingPage />);
    fillAndSubmit();
    expect(await screen.findByText('Não foi possível enviar. Tente outra vez daqui a pouco.')).toBeInTheDocument();
  });

  it('switches the page to English', () => {
    render(<LandingPage />);
    fireEvent.click(screen.getByRole('button', { name: 'EN' }));

    expect(document.documentElement.lang).toBe('en');
    expect(screen.getByRole('heading', { level: 1, name: 'Stop the VAT surprises at the end of the quarter.' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Keep me posted' })).toBeEnabled();
  });
});

describe('privacy notice', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', memoryStorage());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('states the controller placeholders, NIFs, processors, and contact', () => {
    render(<PrivacyPage />);

    expect(screen.getByRole('heading', { name: 'Privacidade' })).toBeInTheDocument();
    expect(screen.queryByText('TODO')).not.toBeInTheDocument();
    expect(screen.queryByText(/Confirmar com Gildo/)).not.toBeInTheDocument();
    expect(screen.queryByText(/a confirmar/)).not.toBeInTheDocument();
    expect(screen.getByText('Nome: Hermenegildo Jerónimo dos Santos')).toBeInTheDocument();
    expect(screen.getByText('Morada e NIF disponibilizados mediante pedido')).toBeInTheDocument();
    expect(screen.getAllByText('contacto@invoflow.pt').length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText('hermeny7@hotmail.com')).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Transferências internacionais' })).toBeInTheDocument();
    expect(screen.getByText(/EU-US Data Privacy Framework/)).toBeInTheDocument();
    expect(screen.getAllByText(/incluindo NIFs/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Hetzner/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Cloudflare R2/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Clerk/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Sentry/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('heading', { name: 'Direitos' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Lista de espera' })).toBeInTheDocument();
    expect(screen.getByText(/utm_source, utm_medium e utm_campaign/)).toBeInTheDocument();
    expect(screen.getByText('O registo da lista não inclui o endereço IP.')).toBeInTheDocument();
    expect(screen.getByText(/Não há uma forma automática de sair da lista/)).toBeInTheDocument();
    expect(screen.getByText(/durante 10 anos/)).toBeInTheDocument();
    expect(document.documentElement.lang).toBe('pt');
    fireEvent.click(screen.getByRole('button', { name: 'EN' }));
    expect(document.documentElement.lang).toBe('en');
    fireEvent.click(screen.getByRole('button', { name: 'PT' }));
    expect(document.documentElement.lang).toBe('pt');
    fireEvent.click(screen.getByRole('button', { name: 'EN' }));
    expect(document.documentElement.lang).toBe('en');
  });

  it('names Resend on the waitlist confirmation and does not promise more mail', () => {
    render(<PrivacyPage />);

    expect(screen.getByText(/Resend — envia o email de confirmação da lista de espera/)).toBeInTheDocument();
    expect(screen.getByText(/e Resend \(email de confirmação da lista de espera\) são empresas estabelecidas nos Estados Unidos/)).toBeInTheDocument();
    expect(screen.getByText(/cláusulas contratuais-tipo/)).toBeInTheDocument();
    expect(screen.getByText(/Depois de uma inscrição nova, enviamos um email de confirmação para esse endereço/)).toBeInTheDocument();
    expect(screen.queryByText(/emails de confirmação/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'EN' }));

    expect(screen.getByText(/Resend — sends the waitlist confirmation email and receives the signup email address/)).toBeInTheDocument();
    expect(screen.getByText(/and Resend \(waitlist confirmation email\) are companies established in the United States/)).toBeInTheDocument();
    expect(screen.getByText(/standard contractual clauses/)).toBeInTheDocument();
    expect(screen.getByText(/After a new signup, we send one confirmation email to that address/)).toBeInTheDocument();
  });

  it('switches to the English notice', () => {
    render(<PrivacyPage />);
    fireEvent.click(screen.getByRole('button', { name: 'EN' }));

    expect(screen.getByRole('heading', { name: 'Privacy' })).toBeInTheDocument();
    expect(screen.queryByText('TODO')).not.toBeInTheDocument();
    expect(screen.getByText('Name: Hermenegildo Jerónimo dos Santos')).toBeInTheDocument();
    expect(screen.getByText('Address and NIF are available on request')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'International transfers' })).toBeInTheDocument();
    expect(screen.getAllByText(/including NIFs/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('heading', { name: 'Your rights' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Waitlist' })).toBeInTheDocument();
    expect(screen.getByText(/utm_source, utm_medium and utm_campaign/)).toBeInTheDocument();
    expect(screen.getByText('The waitlist record does not include the IP address.')).toBeInTheDocument();
    expect(screen.getByText(/no automated way to leave the list/)).toBeInTheDocument();
    expect(screen.getByText(/keeps them for 10 years/)).toBeInTheDocument();
  });

  it('does not add an IP item to the waitlist list; contact is contacto@invoflow.pt', () => {
    render(<PrivacyPage />);

    const heading = screen.getByRole('heading', { name: 'Lista de espera' });
    const list = heading.nextElementSibling?.nextElementSibling as HTMLElement;
    expect(list.tagName).toBe('UL');
    expect(list).not.toHaveTextContent(/\bIP\b/);
    expect(list).not.toHaveTextContent(/endereço IP/i);
    const removal = screen.getByText(/Não há uma forma automática de sair da lista/);
    expect(removal).not.toHaveTextContent(/contacto@invoflow\.pt/);
    expect(screen.getAllByText('contacto@invoflow.pt').length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText('hermeny7@hotmail.com')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'EN' }));
    const enHeading = screen.getByRole('heading', { name: 'Waitlist' });
    const enList = enHeading.nextElementSibling?.nextElementSibling as HTMLElement;
    expect(enList.tagName).toBe('UL');
    expect(enList).not.toHaveTextContent(/\bIP\b/);
    const enRemoval = screen.getByText(/no automated way to leave the list/i);
    expect(enRemoval).not.toHaveTextContent(/contacto@invoflow\.pt/);
    expect(screen.getAllByText('contacto@invoflow.pt').length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText('hermeny7@hotmail.com')).not.toBeInTheDocument();
  });
});
