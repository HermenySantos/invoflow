import { fireEvent, render, screen } from '@testing-library/react';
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
    expect(await screen.findByText('Muitos pedidos. A espera pode ir até uma hora.')).toBeInTheDocument();
  });

  it('uses a shorter Retry-After when the header is under an hour', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': '90' }),
    } as Response);
    render(<LandingPage />);
    fillAndSubmit();
    expect(await screen.findByText('Muitos pedidos. Tente outra vez dentro de 90 s.')).toBeInTheDocument();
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
    expect(screen.getAllByText('hermeny7@hotmail.com').length).toBeGreaterThanOrEqual(1);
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
});
