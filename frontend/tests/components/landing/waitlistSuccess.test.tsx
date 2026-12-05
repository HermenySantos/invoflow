import { randomBytes } from 'node:crypto';
import { spawn } from 'node:child_process';
import { createServer, request as httpRequest, type Server } from 'node:http';
import { connect as connectTcp } from 'node:net';
import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import postcss from 'postcss';
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LandingPage, WAITLIST_WBR, waitlistAddressPieces } from '@/components/landing/LandingPage';

const CSS_PATH = path.resolve(__dirname, '../../../components/landing/demand.css');

/** RFC 5321's 254-character ceiling, with no break opportunity except overflow-wrap. */
const LONG_EMAIL = `${'a'.repeat(243)}@example.pt`;
const SAMPLE_EMAIL = 'maria.santos.contabilidade@gmail.com';

function addressHtml(address: string) {
  return waitlistAddressPieces(address).map((piece) => (
    piece === WAITLIST_WBR
      ? '<wbr>'
      : piece.replace(/[&<>"']/g, (ch) => `&#${ch.charCodeAt(0)};`)
  )).join('');
}

/** Offsets where a <wbr> belongs: after each local-part dot, before @, before each domain dot. */
function breakOffsets(address: string) {
  const at = address.lastIndexOf('@');
  const local = at === -1 ? address : address.slice(0, at);
  const domain = at === -1 ? '' : address.slice(at + 1);
  const offsets: number[] = [];
  for (let i = 0; i < local.length; i += 1) {
    if (local[i] === '.') offsets.push(i + 1);
  }
  if (at !== -1) {
    offsets.push(at);
    for (let i = 0; i < domain.length; i += 1) {
      if (domain[i] === '.') offsets.push(at + 1 + i);
    }
  }
  return offsets;
}

function wbrOffsets(element: HTMLElement) {
  let offset = 0;
  const found: number[] = [];
  const walk = (node: Node) => {
    node.childNodes.forEach((child) => {
      if (child.nodeType === Node.TEXT_NODE) offset += child.textContent?.length ?? 0;
      else if (child.nodeName === 'WBR') found.push(offset);
      else walk(child);
    });
  };
  walk(element);
  return found;
}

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

function succeed() {
  vi.mocked(fetch).mockResolvedValue({ ok: true, status: 200 } as Response);
}

function submit(email: string) {
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } });
  fireEvent.click(screen.getByRole('checkbox'));
  fireEvent.click(screen.getByRole('button', { name: 'Avisem-me' }));
}

function cssDecls(selector: string) {
  const root = postcss.parse(readFileSync(CSS_PATH, 'utf8'));
  const decls: Record<string, string> = {};
  root.walkRules((rule) => {
    const matches = rule.selector.split(',').some((part) => part.trim() === selector);
    if (!matches) return;
    rule.walkDecls((decl) => {
      decls[decl.prop] = decl.value;
    });
  });
  return decls;
}

describe('waitlist success state', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', memoryStorage());
    vi.stubGlobal('fetch', vi.fn());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('breaks the address at dots and @ without changing the copied text', async () => {
    succeed();
    render(<LandingPage />);
    const address = 'maria.santos.contabilidade@gmail.com';
    submit(address);

    const strong = (await screen.findByRole('heading', { name: 'Obrigado. Está na lista.' }))
      .closest('#thanks')
      ?.querySelector('strong');
    expect(strong?.textContent).toBe(address);
    expect(strong?.textContent).not.toMatch(/[\u200B\u200C\u200D\uFEFF\u00AD]/);
    expect(wbrOffsets(strong as HTMLElement)).toEqual(breakOffsets(address));
  });

  it('shows the exact trimmed address inside the thanks focus target', async () => {
    succeed();
    render(<LandingPage />);
    submit('  ana@oficina.pt  ');

    expect(await screen.findByRole('heading', { name: 'Obrigado. Está na lista.' })).toBeInTheDocument();
    expect(screen.getByText('O seu email ficou na lista para novidades da Invoflow.')).toBeInTheDocument();

    const thanks = document.getElementById('thanks');
    expect(thanks).toHaveFocus();
    const strong = thanks?.querySelector('strong');
    expect(strong?.tagName).toBe('STRONG');
    expect(strong).toHaveClass('thanks__email');
    expect(strong?.textContent).toBe('ana@oficina.pt');
    expect(thanks?.textContent).toContain('ana@oficina.pt');
    expect(thanks?.textContent).not.toMatch(/envi[aá]mos|confirmação|substitu|removid|was sent|replaced|removed/i);

    fireEvent.click(screen.getByRole('button', { name: 'EN' }));
    const english = screen.getByRole('button', { name: /^Use a different email/ });
    expect((english.textContent ?? '').replace(/\s+/g, ' ').trim().startsWith('Use a different email')).toBe(true);
    expect(english).not.toHaveAttribute('aria-label');
    expect(document.querySelector('#thanks strong')?.textContent).toBe('ana@oficina.pt');
  });

  it('restores the form from Usar outro email with the address focused and selected', async () => {
    succeed();
    const selected: HTMLInputElement[] = [];
    const original = HTMLInputElement.prototype.select;
    HTMLInputElement.prototype.select = function select(this: HTMLInputElement) {
      selected.push(this);
      return original.call(this);
    };
    try {
      render(<LandingPage />);
      submit('  ana@oficina.pt  ');
      const correct = await screen.findByRole('button', { name: /^Usar outro email/ });
      const visible = (correct.textContent ?? '').replace(/\s+/g, ' ').trim();
      expect(visible.startsWith('Usar outro email')).toBe(true);
      expect(correct).not.toHaveAttribute('aria-label');
      expect(correct).toHaveAccessibleName(new RegExp(`^${visible.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`));
      expect(correct.className).toContain('btn--quiet');
      expect(correct).toHaveAttribute('type', 'button');
      expect(correct.getAttribute('style')).toBeNull();

      fireEvent.click(correct);

      const email = document.getElementById('email') as HTMLInputElement;
      expect(email.value).toBe('ana@oficina.pt');
      expect(email).toHaveFocus();
      expect(selected).toContain(email);
      expect(screen.getByRole('checkbox')).toBeChecked();
      expect(email).toHaveAttribute('type', 'email');
      expect(email.getAttribute('spellcheck')).toBeNull();
      expect(email.getAttribute('autocapitalize')).toBeNull();
      expect(email.getAttribute('maxlength')).toBeNull();
      expect(screen.getByRole('button', { name: 'Avisem-me' })).toBeEnabled();
    } finally {
      HTMLInputElement.prototype.select = original;
    }
  });

  it('sends one more POST when the corrected address is submitted again', async () => {
    succeed();
    render(<LandingPage />);
    submit('ana@oficina.pt');
    fireEvent.click(await screen.findByRole('button', { name: /^Usar outro email/ }));

    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'rita@oficina.pt' } });
    expect(screen.getByRole('checkbox')).toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: 'Avisem-me' }));

    expect(await screen.findByRole('heading', { name: 'Obrigado. Está na lista.' })).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledTimes(2);
    const calls = vi.mocked(fetch).mock.calls;
    for (const [url, init] of calls) {
      expect(url).toBe('/api/waitlist');
      expect(init?.method).toBe('POST');
    }
    expect(JSON.parse(String(calls[1][1]?.body))).toMatchObject({
      email: 'rita@oficina.pt',
      consent: true,
    });
    const thanks = document.getElementById('thanks');
    expect(thanks?.querySelector('strong')?.textContent).toBe('rita@oficina.pt');
    expect(thanks?.textContent).not.toMatch(/substitu|removid|replaced|removed|envi[aá]mos|confirmação/i);
    expect(thanks?.textContent).not.toContain('ana@oficina.pt');
  });

  it('adds no live region on the thanks state', async () => {
    succeed();
    render(<LandingPage />);
    const before = document.querySelectorAll('[aria-live]').length;
    submit('ana@oficina.pt');
    expect(await screen.findByRole('heading', { name: 'Obrigado. Está na lista.' })).toBeInTheDocument();
    const target = document.getElementById('thanks');
    expect(target?.querySelector('[aria-live], [role="status"], [role="alert"], [role="log"]')).toBeNull();
    expect(document.querySelectorAll('[aria-live]').length).toBeLessThanOrEqual(before);
    expect(target?.outerHTML).not.toMatch(/aria-live|role="status"/);
  });
});

describe('waitlist success styles', () => {
  const root = postcss.parse(readFileSync(CSS_PATH, 'utf8'));

  it('wraps the address with overflow-wrap anywhere and paints it in --ink', () => {
    const email = cssDecls('.demand .thanks__email');
    expect(email['overflow-wrap']).toBe('anywhere');
    expect(email.color).toBe('var(--ink)');
    expect(email['min-width']).toBe('0');
  });

  it('gives the quiet correction button a 44px hit target and the 2px --ink focus outline', () => {
    const quiet = cssDecls('.demand .btn--quiet');
    const thanksButton = cssDecls('.demand .thanks .btn--quiet');
    expect(parseFloat(quiet['min-height'])).toBeGreaterThanOrEqual(44);
    expect(parseFloat(thanksButton['min-width'])).toBeGreaterThanOrEqual(44);
    if (thanksButton['min-height']) {
      expect(parseFloat(thanksButton['min-height'])).toBeGreaterThanOrEqual(44);
    }
    expect(cssDecls('.demand :focus-visible').outline).toBe('2px solid var(--ink)');
    root.walkRules((rule) => {
      if (!rule.selector.includes('btn--quiet') || !rule.selector.includes('focus')) return;
      rule.walkDecls('outline', (decl) => {
        expect(decl.value).not.toMatch(/none|\b0\b/);
      });
    });
  });
});

const CHROME = ['/opt/google/chrome/chrome', '/usr/bin/google-chrome-stable'].find((candidate) => existsSync(candidate));

type Probe = {
  innerWidth: number;
  innerHeight: number;
  docScrollWidth: number;
  docClientWidth: number;
  emailScrollWidth: number;
  emailClientWidth: number;
  emailHeight: number;
  emailLeft: number;
  emailRight: number;
  overflowWrap: string;
  color: string;
  buttonWidth: number;
  buttonHeight: number;
  outlineWidth: string;
  outlineStyle: string;
  outlineColor: string;
  outline: string;
  focusVisible: boolean;
  active: boolean;
  ariaLabel: string | null;
  buttonText: string;
  lines: string[];
  text: string;
};

function httpJson(url: string, method: string) {
  return new Promise<unknown>((resolve, reject) => {
    const req = httpRequest(url, { method }, (response) => {
      let body = '';
      response.on('data', (chunk) => { body += chunk; });
      response.on('end', () => {
        if ((response.statusCode ?? 500) >= 400) {
          reject(new Error(`${method} ${url} -> ${response.statusCode} ${body}`));
          return;
        }
        resolve(JSON.parse(body));
      });
    });
    req.on('error', reject);
    req.end();
  });
}

function listen(server: Server) {
  return new Promise<void>((resolve) => {
    server.listen(0, '127.0.0.1', () => resolve());
  });
}

function successFixture(email: string) {
  return `<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <link rel="stylesheet" href="/demand.css">
  <!-- Tailwind preflight zeroes the body margin on the real page. This fixture is demand.css only. -->
  <style>html,body{margin:0}</style>
</head>
<body>
  <div class="demand">
    <section class="section finale ledger-paper" id="lista">
      <div class="wrap">
        <div class="finale__grid">
          <div class="formcard">
            <div class="thanks" id="thanks" tabindex="-1">
              <h3 class="thanks__title">Obrigado. Está na lista.</h3>
              <p>O seu email ficou na lista para novidades da Invoflow.</p>
              <strong class="thanks__email">${email}</strong>
              <button type="button" class="btn btn--quiet"><span>Usar outro email</span></button>
            </div>
          </div>
          <figure class="fan"></figure>
        </div>
      </div>
    </section>
  </div>
  <pre id="probe"></pre>
  <script>
    function emailLines(element) {
      const range = document.createRange();
      const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
      const chars = [];
      let node;
      while ((node = walker.nextNode())) {
        const text = node.textContent || '';
        for (let i = 0; i < text.length; i += 1) {
          range.setStart(node, i);
          range.setEnd(node, i + 1);
          const rect = range.getClientRects()[0];
          if (!rect) continue;
          chars.push({ ch: text[i], top: rect.top });
        }
      }
      const lines = [];
      let line = '';
      let top = null;
      chars.forEach((item) => {
        if (top !== null && Math.abs(item.top - top) > 4) {
          lines.push(line);
          line = item.ch;
          top = item.top;
        } else {
          line += item.ch;
          if (top === null) top = item.top;
        }
      });
      if (line) lines.push(line);
      return lines;
    }
    function writeProbe() {
      const email = document.querySelector('#thanks strong');
      const button = document.querySelector('#thanks button');
      const box = button.getBoundingClientRect();
      const emailBox = email.getBoundingClientRect();
      const outline = getComputedStyle(button);
      const emailStyle = getComputedStyle(email);
      const doc = document.documentElement;
      document.getElementById('probe').textContent = JSON.stringify({
        innerWidth: window.innerWidth,
        innerHeight: window.innerHeight,
        docScrollWidth: doc.scrollWidth,
        docClientWidth: doc.clientWidth,
        emailScrollWidth: email.scrollWidth,
        emailClientWidth: email.clientWidth,
        emailHeight: emailBox.height,
        emailLeft: emailBox.left,
        emailRight: emailBox.right,
        overflowWrap: emailStyle.overflowWrap,
        color: emailStyle.color,
        buttonWidth: box.width,
        buttonHeight: box.height,
        outlineWidth: outline.outlineWidth,
        outlineStyle: outline.outlineStyle,
        outlineColor: outline.outlineColor,
        outline: outline.outline,
        focusVisible: button.matches(':focus-visible'),
        active: document.activeElement === button,
        ariaLabel: button.getAttribute('aria-label'),
        buttonText: button.textContent.trim(),
        lines: emailLines(email),
        text: email.textContent,
      });
    }
    writeProbe();
    window.__probe = writeProbe;
  </script>
</body>
</html>`;
}

/**
 * jsdom replaces global WebSocket, and that client cannot open the DevTools socket.
 * This speaks the few text frames the probe needs.
 */
function openDevtoolsSocket(wsUrl: string) {
  const url = new URL(wsUrl);
  const key = randomBytes(16).toString('base64');
  return new Promise<{ send: (text: string) => void; onMessage: (fn: (text: string) => void) => void; close: () => void }>((resolve, reject) => {
    const socket = connectTcp({ host: url.hostname, port: Number(url.port) });
    const listeners = new Set<(text: string) => void>();
    let buffer = Buffer.alloc(0);
    let open = false;
    const fail = (error: Error) => {
      if (!open) reject(error);
    };
    socket.on('error', fail);
    socket.on('connect', () => {
      socket.write(
        `GET ${url.pathname}${url.search} HTTP/1.1\r\n` +
        `Host: ${url.host}\r\n` +
        'Upgrade: websocket\r\n' +
        'Connection: Upgrade\r\n' +
        `Sec-WebSocket-Key: ${key}\r\n` +
        'Sec-WebSocket-Version: 13\r\n\r\n',
      );
    });
    socket.on('data', (chunk: Buffer) => {
      buffer = Buffer.concat([buffer, chunk]);
      if (!open) {
        const headerEnd = buffer.indexOf('\r\n\r\n');
        if (headerEnd < 0) return;
        const header = buffer.subarray(0, headerEnd).toString('utf8');
        buffer = buffer.subarray(headerEnd + 4);
        if (!header.startsWith('HTTP/1.1 101')) {
          socket.destroy();
          fail(new Error(header.split('\r\n')[0] || 'devtools upgrade failed'));
          return;
        }
        open = true;
        resolve({
          send(text: string) {
            const payload = Buffer.from(text);
            const mask = randomBytes(4);
            const head = payload.length < 126
              ? Buffer.from([0x81, 0x80 | payload.length])
              : Buffer.from([0x81, 0xfe, payload.length >> 8, payload.length & 0xff]);
            const masked = Buffer.alloc(payload.length);
            for (let i = 0; i < payload.length; i += 1) masked[i] = payload[i] ^ mask[i % 4];
            socket.write(Buffer.concat([head, mask, masked]));
          },
          onMessage(fn) { listeners.add(fn); },
          close() { socket.end(); },
        });
      }
      while (buffer.length >= 2) {
        const opcode = buffer[0] & 0x0f;
        let length = buffer[1] & 0x7f;
        let offset = 2;
        if (length === 126) {
          if (buffer.length < 4) return;
          length = buffer.readUInt16BE(2);
          offset = 4;
        } else if (length === 127) {
          if (buffer.length < 10) return;
          length = Number(buffer.readBigUInt64BE(2));
          offset = 10;
        }
        if (buffer.length < offset + length) return;
        const payload = buffer.subarray(offset, offset + length);
        buffer = buffer.subarray(offset + length);
        if (opcode === 0x1) {
          const text = payload.toString('utf8');
          listeners.forEach((fn) => fn(text));
        }
      }
    });
  });
}

/**
 * Headless Chrome ignores --window-size in this environment (it stays 500px).
 * Device metrics go through DevTools so 320 and 1440 are the real viewports.
 */
async function withChrome<T>(run: (session: {
  measure: (url: string, width: number, height?: number) => Promise<Probe>;
  open: (url: string, width: number, height?: number) => Promise<Probe>;
}) => Promise<T>) {
  const env = { ...process.env };
  // A broken session-bus address makes Chrome retry D-Bus and miss the 8s port wait.
  delete env.DBUS_SESSION_BUS_ADDRESS;
  const chrome = spawn(CHROME!, [
    '--headless=new',
    '--disable-gpu',
    '--no-sandbox',
    '--disable-dev-shm-usage',
    '--hide-scrollbars',
    '--no-first-run',
    '--force-device-scale-factor=1',
    `--user-data-dir=/tmp/invoflow-waitlist-${process.pid}-${Date.now()}`,
    '--remote-debugging-port=0',
    'about:blank',
  ], { stdio: ['ignore', 'pipe', 'pipe'], env });
  let log = '';
  const browserWs = await new Promise<string>((resolve, reject) => {
    const timer = setTimeout(() => {
      chrome.kill();
      reject(new Error(`chrome did not open a debugging port\n${log}`));
    }, 20000);
    const watch = (chunk: Buffer) => {
      log += chunk.toString();
      const match = log.match(/DevTools listening on (ws:\/\/\S+)/);
      if (match) {
        clearTimeout(timer);
        resolve(match[1]);
      }
    };
    chrome.stderr.on('data', watch);
    chrome.stdout.on('data', watch);
  });
  const debugPort = new URL(browserWs).port;
  const target = await httpJson(`http://127.0.0.1:${debugPort}/json/new?${encodeURIComponent('about:blank')}`, 'PUT') as { webSocketDebuggerUrl: string };
  const ws = await openDevtoolsSocket(target.webSocketDebuggerUrl);
  let nextId = 0;
  const pending = new Map<number, (message: { error?: unknown; result?: { result?: { value?: string } } }) => void>();
  ws.onMessage((raw) => {
    const message = JSON.parse(raw) as { id?: number; error?: unknown; result?: { result?: { value?: string } } };
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)!(message);
      pending.delete(message.id);
    }
  });
  const send = (method: string, params: object = {}) => new Promise<{ result?: { result?: { value?: string } } }>((resolve, reject) => {
    const id = ++nextId;
    pending.set(id, (message) => (message.error ? reject(new Error(JSON.stringify(message.error))) : resolve(message)));
    ws.send(JSON.stringify({ id, method, params }));
  });
  await send('Page.enable');
  try {
    const metrics = (width: number, height = 900) => send('Emulation.setDeviceMetricsOverride', {
      width,
      height,
      deviceScaleFactor: 1,
      mobile: false,
    });
    const loadProbe = async (url: string, width: number, height = 900) => {
      await metrics(width, height);
      await send('Page.navigate', { url: `${url}?w=${width}&h=${height}` });
      for (let attempt = 0; attempt < 40; attempt += 1) {
        const evaluated = await send('Runtime.evaluate', {
          expression: `document.getElementById("probe") && location.search.includes("w=${width}") ? document.getElementById("probe").textContent : ""`,
          returnByValue: true,
        });
        const raw = evaluated.result?.result?.value;
        if (raw) return JSON.parse(raw) as Probe;
        await new Promise((resolve) => setTimeout(resolve, 50));
      }
      throw new Error(`no probe at ${width}px`);
    };
    return await run({
      open: loadProbe,
      measure: async (url, width, height = 900) => {
      const rawProbe = await loadProbe(url, width, height);
        await send('Input.dispatchKeyEvent', {
          type: 'keyDown',
          key: 'Tab',
          code: 'Tab',
          windowsVirtualKeyCode: 9,
          nativeVirtualKeyCode: 9,
        });
        await send('Input.dispatchKeyEvent', {
          type: 'keyUp',
          key: 'Tab',
          code: 'Tab',
          windowsVirtualKeyCode: 9,
          nativeVirtualKeyCode: 9,
        });
        const focused = await send('Runtime.evaluate', {
          expression: `(() => {
            const button = document.querySelector('#thanks button');
            const outline = getComputedStyle(button);
            return JSON.stringify({
              outlineWidth: outline.outlineWidth,
              outlineStyle: outline.outlineStyle,
              outlineColor: outline.outlineColor,
              outline: outline.outline,
              focusVisible: button.matches(':focus-visible'),
              active: document.activeElement === button,
            });
          })()`,
          returnByValue: true,
        });
        return { ...rawProbe, ...JSON.parse(focused.result?.result?.value ?? '{}') } as Probe;
      },
    });
  } finally {
    ws.close();
    chrome.kill();
    await new Promise<void>((resolve) => {
      chrome.on('exit', () => resolve());
    });
  }
}

describe('waitlist success layout', () => {
  it.skipIf(!CHROME)('wraps a 254-character address from 320 to 1440 without horizontal scroll', async () => {
    expect(LONG_EMAIL).toHaveLength(254);
    const server = createServer((request, response) => {
      if (request.url?.startsWith('/demand.css')) {
        response.setHeader('content-type', 'text/css');
        response.end(readFileSync(CSS_PATH));
        return;
      }
      const path = (request.url ?? '/').split('?')[0];
      const shown = path === '/sample' ? SAMPLE_EMAIL : LONG_EMAIL;
      response.setHeader('content-type', 'text/html; charset=utf-8');
      response.end(successFixture(addressHtml(shown)));
    });
    await listen(server);
    const address = server.address();
    if (!address || typeof address === 'string') throw new Error('no port');
    const url = `http://127.0.0.1:${address.port}/`;
    const widths = [320, 360, 390, 414, 480, 640, 767, 768, 1023, 1024, 1280, 1440];
    try {
      await withChrome(async ({ measure, open }) => {
      for (const width of widths) {
        const probe = await measure(url, width);
        expect(probe.innerWidth, `viewport ${width}`).toBe(width);
        expect(probe.docScrollWidth, `scroll ${width}`).toBeLessThanOrEqual(probe.docClientWidth + 1);
        expect(probe.emailScrollWidth, `email ${width}`).toBeLessThanOrEqual(probe.emailClientWidth + 1);
        expect(probe.emailLeft, `email left ${width}`).toBeGreaterThanOrEqual(0);
        expect(probe.emailRight, `email right ${width}`).toBeLessThanOrEqual(probe.innerWidth + 1);
        expect(probe.overflowWrap).toBe('anywhere');
        expect(probe.color).toBe('rgb(20, 33, 27)');
        expect(probe.buttonWidth).toBeGreaterThanOrEqual(44);
        expect(probe.buttonHeight).toBeGreaterThanOrEqual(44);
        expect({
          width: probe.outlineWidth,
          style: probe.outlineStyle,
          color: probe.outlineColor,
          outline: probe.outline,
          focusVisible: probe.focusVisible,
          active: probe.active,
        }).toEqual({
          width: '2px',
          style: 'solid',
          color: 'rgb(20, 33, 27)',
          outline: 'rgb(20, 33, 27) solid 2px',
          focusVisible: true,
          active: true,
        });
        expect(probe.ariaLabel).toBeNull();
        expect(probe.buttonText.startsWith('Usar outro email')).toBe(true);
        if (width <= 480) expect(probe.emailHeight).toBeGreaterThan(40);
      }
      const sweep: Array<[number, number]> = [];
      for (let width = 320; width <= 1440; width += 8) sweep.push([width, 900]);
      sweep.push([1366, 645]);
      for (const [width, height] of sweep) {
        const probe = await open(url, width, height);
        expect(probe.innerWidth, `sweep ${width}`).toBe(width);
        if (height === 645) expect(probe.innerHeight, `sweep ${width}`).toBe(645);
        expect(probe.docScrollWidth - probe.docClientWidth, `scroll ${width}`).toBeLessThanOrEqual(1);
        expect(probe.emailScrollWidth - probe.emailClientWidth, `email ${width}`).toBeLessThanOrEqual(1);
        expect(probe.emailLeft, `email left ${width}`).toBeGreaterThanOrEqual(-1);
        expect(probe.emailRight, `email right ${width}`).toBeLessThanOrEqual(probe.innerWidth + 1);
        expect(probe.text, `text ${width}`).toBe(LONG_EMAIL);
        expect(probe.overflowWrap).toBe('anywhere');
      }
      });
    } finally {
      await new Promise<void>((resolve) => server.close(() => resolve()));
    }
  }, 180000);

  it.skipIf(!CHROME)('breaks maria.santos.contabilidade@gmail.com only beside . or @ at phone widths', async () => {
    const server = createServer((request, response) => {
      if (request.url?.startsWith('/demand.css')) {
        response.setHeader('content-type', 'text/css');
        response.end(readFileSync(CSS_PATH));
        return;
      }
      response.setHeader('content-type', 'text/html; charset=utf-8');
      response.end(successFixture(addressHtml(SAMPLE_EMAIL)));
    });
    await listen(server);
    const address = server.address();
    if (!address || typeof address === 'string') throw new Error('no port');
    const url = `http://127.0.0.1:${address.port}/`;
    try {
      await withChrome(async ({ measure }) => {
        for (const width of [320, 360, 390]) {
          const probe = await measure(url, width);
          expect(probe.text).toBe(SAMPLE_EMAIL);
          expect(probe.lines.join('')).toBe(SAMPLE_EMAIL);
          expect(probe.lines.length, `${width} ${JSON.stringify(probe.lines)}`).toBeGreaterThan(1);
          probe.lines.slice(0, -1).forEach((line, index) => {
            const next = probe.lines[index + 1];
            const end = line.slice(-1);
            const start = next.slice(0, 1);
            const besideDotOrAt = end === '.' || end === '@' || start === '.' || start === '@';
            expect(besideDotOrAt, `${width} broke as ${JSON.stringify(probe.lines)}`).toBe(true);
          });
          expect(probe.docScrollWidth - probe.docClientWidth).toBeLessThanOrEqual(1);
        }
      });
    } finally {
      await new Promise<void>((resolve) => server.close(() => resolve()));
    }
  }, 60000);
});
