'use client';

import { FormEvent, Fragment, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import './demand.css';
import { parseRetryAfter, RATE_LIMIT_FALLBACK_SECONDS, useRetryCountdown } from '@/lib/rateLimit';
import { RateLimitNotice } from '@/components/RateLimitNotice';
import { LANG_KEY, LandingLang, landingCopy } from './copy';

type Copy = (typeof landingCopy)['pt'];

const WAITLIST_ENDPOINT = '/api/waitlist';

const LEDGER = [
  { date: '03/10', vendor: 'Exemplo, Lda', net: '100,00', vat: '23,00' },
  { date: '14/10', vendor: 'Papelaria Fictícia', net: '20,00', vat: '4,60' },
  { date: '06/11', vendor: 'Oficina Exemplo', net: '50,00', vat: '11,50' },
  { date: '21/11', vendor: 'Gráfica Modelo', net: '12,00', vat: '2,76' },
] as const;

function PackGlyph({ size = 18 }: { size?: number }) {
  return (
    <svg viewBox="0 0 20 20" width={size} height={size} aria-hidden="true" focusable="false">
      <path
        d="M3 6.5 10 3l7 3.5v7L10 17l-7-3.5z M3 6.5 10 10l7-3.5 M10 10v7"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.3"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function PlayGlyph({ size = 16 }: { size?: number }) {
  return (
    <svg viewBox="0 0 16 16" width={size} height={size} aria-hidden="true" focusable="false">
      <circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" strokeWidth="1.2" />
      <path d="M6.5 5.2v5.6L11 8z" fill="currentColor" />
    </svg>
  );
}

function Wordmark({ label }: { label: string }) {
  return (
    <a className="wordmark" href="#topo" aria-label={label}>
      <svg className="wordmark__mark" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false">
        <rect x="3.5" y="2.5" width="17" height="19" rx="2" fill="none" stroke="currentColor" strokeWidth="1.5" />
        <path d="M7 8h10M7 12h10M7 16h6" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      </svg>
      <span aria-hidden="true">Invoflow</span>
    </a>
  );
}

function Receipt({
  vendor,
  date,
  net,
  vat,
  baseLabel,
  vatLabel,
}: {
  vendor: string;
  date: string;
  net: string;
  vat: string;
  baseLabel: string;
  vatLabel: string;
}) {
  return (
    <>
      <p className="rcpt__v">{vendor}</p>
      <p className="rcpt__d">{date}</p>
      <p className="rcpt__l">
        <span>{baseLabel}</span>
        <span>{net}</span>
      </p>
      <p className="rcpt__l rcpt__l--b">
        <span>{vatLabel}</span>
        <span>{vat}</span>
      </p>
      <i className="rcpt__qr" />
    </>
  );
}

function readUtm() {
  const params = new URLSearchParams(window.location.search);
  const pick = (key: string) => (params.get(key) ?? '').trim().slice(0, 200);
  return {
    utm_source: pick('utm_source'),
    utm_medium: pick('utm_medium'),
    utm_campaign: pick('utm_campaign'),
  };
}

/** Soft breaks only: after a local-part dot, before @, and before a domain dot. <wbr> is not copied. */
export const WAITLIST_WBR = Symbol('wbr');

export function waitlistAddressPieces(address: string): Array<string | typeof WAITLIST_WBR> {
  const at = address.lastIndexOf('@');
  const local = at === -1 ? address : address.slice(0, at);
  const domain = at === -1 ? '' : address.slice(at + 1);
  const pieces: Array<string | typeof WAITLIST_WBR> = [];
  const push = (value: string) => {
    if (!value) return;
    const last = pieces[pieces.length - 1];
    if (typeof last === 'string') pieces[pieces.length - 1] = last + value;
    else pieces.push(value);
  };
  local.split('.').forEach((label, index) => {
    if (index > 0) {
      push('.');
      pieces.push(WAITLIST_WBR);
    }
    push(label);
  });
  if (at !== -1) {
    pieces.push(WAITLIST_WBR);
    push('@');
    domain.split('.').forEach((label, index) => {
      if (index > 0) {
        pieces.push(WAITLIST_WBR);
        push('.');
      }
      push(label);
    });
  }
  return pieces;
}

function WaitlistAddress({ address }: { address: string }) {
  return waitlistAddressPieces(address).map((piece, index) => (
    piece === WAITLIST_WBR ? <wbr key={index} /> : <Fragment key={index}>{piece}</Fragment>
  ));
}

function emailProblem(value: string, t: Copy) {
  const trimmed = value.trim();
  if (!trimmed) return t.errorEmailEmpty;
  if (trimmed.length > 200) return t.errorEmailRejected;
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) return t.errorEmailInvalid;
  return '';
}

function failureMessage(response: Response, t: Copy) {
  if (response.status === 429) {
    const seconds = parseRetryAfter(response.headers.get('Retry-After'));
    // A 5/hour limit counts down in seconds (often a few thousand). From two
    // minutes up, say minutes. The hour sentence stays for a full hour or more,
    // so the form never shows a raw multi-thousand-second count.
    if (seconds != null && seconds < 3600) {
      if (seconds >= 120) {
        const minutes = Math.ceil(seconds / 60);
        return t.errorRateLimitMinutes.replace('{minutes}', String(minutes));
      }
      return t.errorRateLimitSeconds.replace('{seconds}', String(seconds));
    }
    return t.errorRateLimitHour;
  }
  if (response.status === 400 || response.status === 413) return t.errorEmailRejected;
  return t.errorSend;
}

function WaitlistForm({ lang, t }: { lang: LandingLang; t: Copy }) {
  const [email, setEmail] = useState('');
  const [consent, setConsent] = useState(false);
  const [extra, setExtra] = useState('');
  const [errors, setErrors] = useState<{ email?: string; consent?: string; form?: string }>({});
  const { seconds: rateWaitSeconds, start: startRateWait, clear: clearRateWait } = useRetryCountdown();
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState(false);
  const [submitted, setSubmitted] = useState('');
  const thanksRef = useRef<HTMLDivElement>(null);
  const emailRef = useRef<HTMLInputElement>(null);
  const selectOnReturn = useRef(false);

  useEffect(() => {
    setErrors({});
    clearRateWait();
  }, [lang, clearRateWait]);

  useEffect(() => {
    if (done) {
      thanksRef.current?.focus();
      return;
    }
    if (!selectOnReturn.current) return;
    selectOnReturn.current = false;
    const field = emailRef.current;
    if (!field) return;
    field.focus();
    // type=email does not expose selectionStart. select() is what highlights the address.
    field.select();
  }, [done]);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const emailValue = String(data.get('email') ?? '');
    const extraValue = String(data.get('extra') ?? '');
    const consented = data.get('consent') === 'on';
    const next: { email?: string; consent?: string } = {};
    const emailMessage = emailProblem(emailValue, t);
    if (emailMessage) next.email = emailMessage;
    if (!consented) next.consent = t.errorConsent;
    setErrors(next);
    if (next.email || next.consent) {
      document.getElementById(next.email ? 'email' : 'consent')?.focus();
      return;
    }

    setSending(true);
    setErrors({});
    try {
      const response = await fetch(WAITLIST_ENDPOINT, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          email: emailValue,
          consent: true,
          ...readUtm(),
          lang,
          extra: extraValue,
        }),
      });
      if (!response.ok) {
        if (response.status === 429 && lang === 'pt') {
          const seconds = parseRetryAfter(response.headers.get('Retry-After')) ?? RATE_LIMIT_FALLBACK_SECONDS;
          setErrors({});
          startRateWait(seconds);
          setSending(false);
          return;
        }
        setErrors({ form: failureMessage(response, t) });
        setSending(false);
        return;
      }
      setSending(false);
      setSubmitted(emailValue.trim());
      setDone(true);
    } catch {
      setErrors({ form: t.errorSend });
      setSending(false);
    }
  }

  function correctEmail() {
    setEmail(submitted);
    selectOnReturn.current = true;
    setDone(false);
  }

  if (done) {
    return (
      <div className="thanks" id="thanks" tabIndex={-1} ref={thanksRef}>
        <h3 className="thanks__title">{t.thanksTitle}</h3>
        <p>{t.thanksBody}</p>
        <strong className="thanks__email"><WaitlistAddress address={submitted} /></strong>
        <button type="button" className="btn btn--quiet" onClick={correctEmail}>
          <span>{t.correctEmail}</span>
        </button>
      </div>
    );
  }

  return (
    <form id="pilot-form" method="post" action="#lista" noValidate onSubmit={onSubmit} aria-busy={sending}>
      <div className="honeypot" aria-hidden="true">
        <label htmlFor="extra">Outro</label>
        <input
          id="extra"
          name="extra"
          type="text"
          tabIndex={-1}
          autoComplete="off"
          value={extra}
          onChange={(event) => setExtra(event.target.value)}
        />
      </div>
      <fieldset className="formset" id="formset">
        <div className="field">
          <label htmlFor="email">{t.emailLabel}</label>
          <input
            id="email"
            name="email"
            ref={emailRef}
            type="email"
            autoComplete="email"
            inputMode="email"
            required
            placeholder={t.emailPh}
            aria-describedby="help-email err-email"
            aria-invalid={errors.email ? true : undefined}
            value={email}
            onChange={(event) => {
              const value = event.target.value;
              setEmail(value);
              if (errors.email && !emailProblem(value, t)) {
                setErrors((current) => ({ ...current, email: undefined }));
              }
            }}
          />
          <p className="help" id="help-email">{t.emailHelp}</p>
          <p className="error" id="err-email" role="alert">{errors.email}</p>
        </div>
        <div className="consent-wrap">
          <label className="consent">
            <input
              id="consent"
              name="consent"
              type="checkbox"
              required
              aria-describedby="err-consent"
              aria-invalid={errors.consent ? true : undefined}
              checked={consent}
              onChange={(event) => {
                setConsent(event.target.checked);
                if (event.target.checked && errors.consent) {
                  setErrors((current) => ({ ...current, consent: undefined }));
                }
              }}
            />
            <span>
              {t.consentBody}{' '}
              <Link href="/privacy">{t.consentLink}</Link>.
            </span>
          </label>
          <p className="error" id="err-consent" role="alert">{errors.consent}</p>
        </div>
        <p className="error" id="err-form" role="alert">{errors.form}</p>
        <RateLimitNotice seconds={lang === 'pt' ? rateWaitSeconds : null} />
        <p className="sr-only" id="sending" aria-live="polite">{sending ? t.sending : ''}</p>
        <button className="btn btn--primary btn--lg btn--block" id="submit-pilot" type="submit" disabled={sending || rateWaitSeconds !== null}>
          {t.cta}
        </button>
        <p className="formcard__fine">{t.formFine}</p>
      </fieldset>
    </form>
  );
}

export function LandingPage() {
  const [lang, setLang] = useState<LandingLang>('pt');
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const t = landingCopy[lang];
  const videoRef = useRef<HTMLVideoElement>(null);
  const detailsRef = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    const stored = window.localStorage.getItem(LANG_KEY);
    if (stored === 'en' || stored === 'pt') setLang(stored);
  }, []);

  useEffect(() => {
    const previousLang = document.documentElement.lang;
    const previousTitle = document.title;
    document.documentElement.lang = lang === 'en' ? 'en' : 'pt-PT';
    document.documentElement.classList.add('demand-page');
    document.title = t.metaTitle;
    const description = document.querySelector('meta[name="description"]');
    const previousDescription = description?.getAttribute('content') ?? null;
    if (description) description.setAttribute('content', t.metaDescription);
    return () => {
      document.documentElement.lang = previousLang;
      document.documentElement.classList.remove('demand-page');
      document.title = previousTitle;
      if (description && previousDescription !== null) description.setAttribute('content', previousDescription);
    };
  }, [lang, t.metaTitle, t.metaDescription]);

  useEffect(() => {
    const head = document.querySelector('.masthead');
    if (!head) return;
    const onScroll = () => head.classList.toggle('is-scrolled', window.scrollY > 8);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    const steps = document.querySelectorAll<HTMLElement>('.pstep');
    if (!steps.length || !('IntersectionObserver' in window)) return;
    const wide = window.matchMedia('(min-width: 64em)');
    const observer = new IntersectionObserver(
      (entries) => {
        if (!wide.matches) return;
        entries.forEach((entry) => {
          if (entry.isIntersecting) setStep(Number((entry.target as HTMLElement).dataset.step));
        });
      },
      { rootMargin: '-45% 0px -45% 0px' },
    );
    steps.forEach((node) => observer.observe(node));
    return () => observer.disconnect();
  }, []);

  const choose = (next: LandingLang) => {
    setLang(next);
    window.localStorage.setItem(LANG_KEY, next);
  };

  const chooseStep = (next: number) => setStep(next);

  const openDemo = () => {
    if (detailsRef.current) detailsRef.current.open = true;
  };

  const on = (n: number) => (step === n ? 'is-on' : undefined);
  const pains = [
    ['pain1Title', 'pain1Body', 'paper-card paper-card--envelope drop'],
    ['pain2Title', 'pain2Body', 'paper-card paper-card--thermal drop'],
    ['pain3Title', 'pain3Body', 'paper-card paper-card--note drop'],
    ['pain4Title', 'pain4Body', 'paper-card paper-card--page drop'],
  ] as const;
  const steps = [
    ['step1Title', 'step1Body'],
    ['step2Title', 'step2Body'],
    ['step3Title', 'step3Body'],
  ] as const;
  const limits = [
    ['i', 'lim1a', 'lim1b'],
    ['ii', 'lim2a', 'lim2b'],
    ['iii', 'lim3a', 'lim3b'],
    ['iv', 'lim4a', 'lim4b'],
    ['v', 'lim5a', 'lim5b'],
    ['vi', 'lim6a', 'lim6b'],
  ] as const;
  const faqs: Array<readonly ['faq1Q' | 'faq2Q' | 'faq3Q' | 'faq4Q' | 'faq5Q' | 'faq6Q' | 'faq7Q', 'faq1A' | 'faq2A' | 'faq3A' | 'faq4A' | 'faq5A' | 'faq6A' | 'faq7A']> = [
    ['faq1Q', 'faq1A'],
    ['faq2Q', 'faq2A'],
    ['faq3Q', 'faq3A'],
    ['faq4Q', 'faq4A'],
    ['faq5Q', 'faq5A'],
    ['faq6Q', 'faq6A'],
    ['faq7Q', 'faq7A'],
  ];

  return (
    <div className={lang === 'en' ? 'demand lang-en' : 'demand'}>
      <a className="skip" href="#conteudo">{t.skip}</a>
      <header className="masthead" id="topo">
        <div className="wrap masthead__row">
          <Wordmark label={t.wordmarkLabel} />
          <nav className="masthead__nav" aria-label={t.navLabel}>
            <a href="#como">{t.navHow}</a>
            <a href="#limites">{t.navLimits}</a>
            <a href="#perguntas">{t.navFaq}</a>
          </nav>
          <div className="masthead__actions">
            <div className="lang" role="group" aria-label="Idioma / Language">
              <button type="button" className="lang__opt" aria-pressed={lang === 'pt'} lang="pt-PT" onClick={() => choose('pt')}>PT</button>
              <button type="button" className="lang__opt" aria-pressed={lang === 'en'} lang="en" onClick={() => choose('en')}>EN</button>
            </div>
            <a className="btn btn--outline btn--sm" href="#lista">{t.cta}</a>
          </div>
        </div>
      </header>

      <main id="conteudo">
        <section className="hero paper" aria-labelledby="hero-title">
          <div className="wrap hero__grid">
            <div className="hero__copy">
              <p className="kicker">{t.eyebrow}</p>
              <h1 id="hero-title" className="display">{t.heroTitle}</h1>
              <p className="lede">{t.heroSub}</p>
              <div className="hero__actions">
                <div className="hero__cta">
                  <a className="btn btn--primary btn--lg" href="#lista">{t.cta}</a>
                  <p className="friction">{t.friction}</p>
                  <p className="caveat">{t.caveat}</p>
                </div>
                <a className="btn btn--quiet" href="#demonstracao" onClick={openDemo}>
                  <PlayGlyph />
                  <span>{t.seeDemo}</span>
                </a>
              </div>
            </div>

            <div className="stage is-done" id="stage">
              <div className="pile" aria-hidden="true">
                {LEDGER.map((row, index) => (
                  <div className="rcpt" data-r={index} key={row.vendor}>
                    <Receipt {...row} baseLabel={t.rBase} vatLabel={t.rVat} />
                  </div>
                ))}
              </div>
              <figure className="sheet" aria-labelledby="sheet-cap">
                <div className="sheet__head">
                  <div>
                    <p className="sheet__eyebrow">{t.sheetEyebrow}</p>
                    <p className="sheet__period">{t.sheetPeriod}</p>
                  </div>
                  <p className="flag">{t.sheetFlag}</p>
                </div>
                <table className="ledger">
                  <caption className="sr-only">{t.sheetTableCap}</caption>
                  <thead>
                    <tr>
                      <th scope="col">{t.colDate}</th>
                      <th scope="col">{t.colVendor}</th>
                      <th scope="col" className="num col-base">{t.colBase}</th>
                      <th scope="col" className="num">{t.colVat}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {LEDGER.map((row) => (
                      <tr key={row.vendor}>
                        <td>{row.date}</td>
                        <td>{row.vendor}</td>
                        <td className="num col-base">{row.net}</td>
                        <td className="num">{row.vat}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot>
                    <tr className="ledger__sub">
                      <th scope="row" colSpan={2}>{t.rowExpenses}</th>
                      <td className="col-base" aria-hidden="true" />
                      <td className="num"><span className="fig">− 41,86</span></td>
                    </tr>
                    <tr className="ledger__sub">
                      <th scope="row" colSpan={2}>{t.rowSales}</th>
                      <td className="col-base" aria-hidden="true" />
                      <td className="num"><span className="fig">230,00</span></td>
                    </tr>
                    <tr className="ledger__grand">
                      <th scope="row" colSpan={2}>{t.rowEstimate}</th>
                      <td className="col-base" aria-hidden="true" />
                      <td className="num">
                        <span className="ledger__total">
                          <span className="fig fig--total">188,14</span>
                          <span className="dbl" aria-hidden="true" />
                        </span>
                      </td>
                    </tr>
                  </tfoot>
                </table>
                <div className="sheet__pack">
                  <PackGlyph />
                  <span>{t.sheetPack}</span>
                </div>
                <div className="sheet__foot">
                  <figcaption id="sheet-cap" className="sheet__cap">{t.sheetCap}</figcaption>
                </div>
              </figure>
            </div>
          </div>
        </section>

        <section className="section pain kraft" aria-labelledby="pain-title">
          <div className="wrap">
            <header className="section__head">
              <p className="kicker" aria-hidden="true">02</p>
              <h2 id="pain-title" className="h2">{t.painTitle}</h2>
            </header>
            <div className="scene">
              <ol className="mess">
                {pains.map(([title, body, card]) => (
                  <li className={card} key={title}>
                    <span className="pc__mark" aria-hidden="true" />
                    <h3 className="pc__title">{t[title]}</h3>
                    <p>{t[body]}</p>
                  </li>
                ))}
              </ol>
              <div className="orderly" aria-hidden="true">
                <p className="orderly__tag">{t.withInvoflow}</p>
                <ul className="orderly__list">
                  {LEDGER.map((row) => (
                    <li key={row.vendor}>
                      <span>{row.vendor}</span>
                      <b className="badge badge--ok">{t.appReady}</b>
                    </li>
                  ))}
                </ul>
                <p className="orderly__pack">
                  <PackGlyph size={16} />
                  <span>{t.sheetPack}</span>
                </p>
              </div>
            </div>
            <p className="closing">{t.painClosing}</p>
          </div>
        </section>

        <section className="section how paper" id="como" aria-labelledby="how-title">
          <div className="wrap">
            <header className="section__head">
              <p className="kicker" aria-hidden="true">03</p>
              <h2 id="how-title" className="h2">{t.howTitle}</h2>
            </header>
            <div className="product">
              <div className="product__steps">
                <ol className="psteps">
                  {steps.map(([title, body], index) => (
                    <li className={step === index ? 'pstep is-active' : 'pstep'} data-step={index} key={title}>
                      <h3 className="pstep__h">
                        <button
                          type="button"
                          className="pstep__btn"
                          aria-pressed={step === index}
                          onClick={() => chooseStep(index)}
                        >
                          <span className="pstep__no" aria-hidden="true">{index + 1}</span>
                          <span>{t[title]}</span>
                        </button>
                      </h3>
                      <p>{t[body]}</p>
                    </li>
                  ))}
                </ol>
                <details className="video" id="demonstracao" ref={detailsRef}>
                  <summary>
                    <PlayGlyph size={18} />
                    <span>{t.seeDemo}</span>
                  </summary>
                  <figure className="demo">
                    <div className="demo__bar">
                      <span className="demo__dots" aria-hidden="true"><i /><i /><i /></span>
                      <span>Invoflow · 0:18</span>
                    </div>
                    <div className={playing ? 'demo__stage' : 'demo__stage is-idle'}>
                      <video
                        id="demo-video"
                        ref={videoRef}
                        controls={playing}
                        muted
                        playsInline
                        preload="none"
                        poster="/assets/poster-review.webp"
                        width={540}
                        height={600}
                        aria-label={t.posterAlt}
                      >
                        <source src="/assets/demo-short.mp4" type="video/mp4" />
                        <track kind="captions" src="/assets/captions-pt.vtt" srcLang="pt" label="Português" default={lang !== 'en'} />
                        <track kind="captions" src="/assets/captions-en.vtt" srcLang="en" label="English" default={lang === 'en'} />
                      </video>
                      {playing ? null : (
                        <button
                          type="button"
                          className="demo__play"
                          onClick={() => {
                            setPlaying(true);
                            const video = videoRef.current;
                            if (!video) return;
                            video.muted = true;
                            video.play();
                            video.focus();
                          }}
                        >
                          <PlayGlyph size={22} />
                          <span>{t.seeDemo}</span>
                        </button>
                      )}
                    </div>
                    <figcaption className="demo__cap">{t.demoCaption}</figcaption>
                  </figure>
                </details>
              </div>

              <div className="desk kraft" id="desk" data-state={step} aria-hidden="true">
                <p className="flag desk__flag">{t.sheetFlag}</p>
                <div className="prop prop--receipt">
                  <Receipt vendor="Papelaria Fictícia" date="14/10" net="20,00" vat="4,60" baseLabel={t.rBase} vatLabel={t.rVat} />
                </div>
                <div className="prop prop--zoom">
                  <p className="zoom__v">Gráfica Modelo</p>
                  <p className="zoom__row">
                    <b className="badge badge--warn">{t.appReview}</b>
                    <span>{t.appLowConf}</span>
                  </p>
                </div>
                <div className="prop prop--pack">
                  <div className="doc doc--zip"><b>ZIP</b><span>{t.orig}</span></div>
                  <div className="doc doc--csv"><b>CSV</b><i /><i /><i /></div>
                  <div className="doc doc--pdf"><b>PDF</b><i /><i /><i /></div>
                </div>
                <div className="phone">
                  <div className="phone__screen">
                    <p className="app__bar">
                      <span className={`app__title ${on(0) ?? ''}`} data-s="0">{t.appUpload}</span>
                      <span className={`app__title ${on(1) ?? ''}`} data-s="1">{t.appReceipts}</span>
                      <span className={`app__title ${on(2) ?? ''}`} data-s="2">{t.appVat}</span>
                    </p>
                    <div className="screens">
                      <div className={`screen screen--cam ${on(0) ?? ''}`} data-s="0">
                        <div className="cam">
                          <div className="cam__paper">
                            <Receipt vendor="Papelaria Fictícia" date="14/10" net="20,00" vat="4,60" baseLabel={t.rBase} vatLabel={t.rVat} />
                          </div>
                          <i className="cam__c cam__c--tl" />
                          <i className="cam__c cam__c--tr" />
                          <i className="cam__c cam__c--bl" />
                          <i className="cam__c cam__c--br" />
                          <i className="cam__scan" />
                        </div>
                        <div className="cam__controls"><span className="cam__shutter" /></div>
                        <p className="app__ghost">{t.appTake}</p>
                      </div>
                      <div className={`screen screen--list ${on(1) ?? ''}`} data-s="1">
                        <ul className="alist">
                          {LEDGER.map((row, index) => (
                            <li className={index === 3 ? 'is-flag' : undefined} key={row.vendor}>
                              <span className="alist__v">{row.vendor}<small>{row.date}</small></span>
                              <span className="alist__n">{row.vat}</span>
                              <b className={index === 3 ? 'badge badge--warn' : 'badge badge--ok'}>
                                {index === 3 ? t.appReview : t.appReady}
                              </b>
                            </li>
                          ))}
                        </ul>
                      </div>
                      <div className={`screen screen--vat ${on(2) ?? ''}`} data-s="2">
                        <div className="acard">
                          <p className="acard__period">{t.sheetPeriod}</p>
                          <p className="acard__label">{t.rowEstimate}</p>
                          <p className="acard__big"><span>188,14</span><small>EUR</small></p>
                        </div>
                        <div className="arows">
                          <p><span>{t.rowExpenses}</span><span>− 41,86</span></p>
                          <p><span>{t.rowSales}</span><span>230,00</span></p>
                        </div>
                        <p className="abtn">{t.packShort}</p>
                        <p className="achips"><span>ZIP</span><span>CSV</span><span>PDF</span></p>
                      </div>
                    </div>
                    <p className="app__nav">
                      <span className={on(0)} data-s="0">{t.appUpload}</span>
                      <span className={on(1)} data-s="1">{t.appReceipts}</span>
                      <span className={on(2)} data-s="2">{t.appVat}</span>
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="section gains band-deep" aria-labelledby="gains-title">
          <div className="wrap">
            <header className="section__head">
              <p className="kicker" aria-hidden="true">04</p>
              <h2 id="gains-title" className="h2">{t.gainsTitle}</h2>
            </header>
            <ul className="gains__grid">
              <li className="gain">
                <div className="gain__vis" aria-hidden="true">
                  <div className="mini mini--est">
                    <p className="mini__eyebrow">{t.rowEstimate}</p>
                    <p className="mini__big"><span>188,14</span></p>
                    <p className="mini__meta"><span>{t.sheetPeriod}</span><span>{t.sheetFlag}</span></p>
                  </div>
                </div>
                <h3 className="gain__title">{t.gain1Title}</h3>
                <p>{t.gain1Body}</p>
              </li>
              <li className="gain">
                <div className="gain__vis" aria-hidden="true">
                  <ul className="mini mini--list">
                    {LEDGER.slice(0, 3).map((row) => (
                      <li key={row.vendor}><span>{row.vendor}</span><b className="badge badge--ok">{t.appReady}</b></li>
                    ))}
                  </ul>
                </div>
                <h3 className="gain__title">{t.gain2Title}</h3>
                <p>{t.gain2Body}</p>
              </li>
              <li className="gain">
                <div className="gain__vis" aria-hidden="true">
                  <div className="mini mini--files">
                    <span className="file file--zip"><b>ZIP</b><small>{t.orig}</small></span>
                    <span className="file file--csv"><b>CSV</b></span>
                    <span className="file file--pdf"><b>PDF</b></span>
                  </div>
                </div>
                <h3 className="gain__title">{t.gain3Title}</h3>
                <p>{t.gain3Body}</p>
              </li>
              <li className="gain">
                <div className="gain__vis" aria-hidden="true">
                  <div className="mini mini--send">
                    <p className="mini__btn"><PackGlyph size={16} /><span>{t.packShort}</span></p>
                  </div>
                </div>
                <h3 className="gain__title">{t.gain4Title}</h3>
                <p>{t.gain4Body}</p>
              </li>
            </ul>
          </div>
        </section>

        <section className="limits" id="limites" aria-labelledby="limits-title">
          <div className="wrap">
            <header className="limits__head">
              <p className="kicker kicker--on-deep" aria-hidden="true">05</p>
              <h2 id="limits-title" className="h2 h2--on-deep h2--lg">{t.limitsTitle}</h2>
              <p className="limits__intro">{t.limIntro}</p>
            </header>
            <ol className="terms">
              {limits.map(([mark, lead, body]) => (
                <li className="term" key={mark}>
                  <span className="term__no" aria-hidden="true">{mark}</span>
                  <p>
                    <strong className="term__lead">{t[lead]}</strong> {t[body]}
                  </p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="section faq paper" id="perguntas" aria-labelledby="faq-title">
          <div className="wrap">
            <header className="section__head">
              <p className="kicker" aria-hidden="true">06</p>
              <h2 id="faq-title" className="h2">{t.faqTitle}</h2>
            </header>
            <div className="faq__cols">
              {[faqs.slice(0, 4), faqs.slice(4)].map((column) => (
                <div className="accordion" key={column[0][0]}>
                  {column.map(([question, answer]) => (
                    <details className="qa" key={question}>
                      <summary>{t[question]}</summary>
                      <div className="qa__a"><p>{t[answer]}</p></div>
                    </details>
                  ))}
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="section finale ledger-paper" id="lista" aria-labelledby="form-title">
          <div className="wrap">
            <header className="finale__head">
              <p className="kicker" aria-hidden="true">07</p>
              <h2 id="form-title" className="h2 h2--xxl">{t.formTitle}</h2>
              <p className="finale__lede">{t.formIntro}</p>
            </header>
            <div className="finale__grid">
              <div className="formcard">
                <div className="gets">
                  <h3 className="gets__title">{t.termGetTitle}</h3>
                  <ul className="gets__list">
                    <li>{t.termGet1}</li>
                    <li>{t.termGet2}</li>
                    <li>{t.termGet3}</li>
                  </ul>
                </div>
                <WaitlistForm lang={lang} t={t} />
              </div>
              <figure className="fan" aria-labelledby="fan-cap">
                <div className="fan__src" aria-hidden="true">
                  <span className="fan__btn">
                    <PackGlyph size={16} />
                    <span>{t.packShort}</span>
                  </span>
                  <i className="fan__arrow" />
                </div>
                <div className="fan__docs" aria-hidden="true">
                  <div className="bigdoc bigdoc--zip">
                    <p className="bigdoc__type">ZIP</p>
                    <p className="bigdoc__name">{t.orig}</p>
                  </div>
                  <div className="bigdoc bigdoc--csv">
                    <p className="bigdoc__type">CSV</p>
                    <p className="csv">
                      <span>{t.csvHead}</span>
                      <span>03/10;Exemplo, Lda;100,00;23,00</span>
                      <span>14/10;Papelaria Fictícia;20,00;4,60</span>
                    </p>
                    <p className="csv__cap">{t.csvCap}</p>
                  </div>
                  <div className="bigdoc bigdoc--pdf">
                    <p className="bigdoc__type">PDF</p>
                    <p className="pdf__eyebrow">{t.sheetEyebrow}</p>
                    <p className="pdf__period">{t.sheetPeriod}</p>
                    <p className="pdf__row"><span>{t.rowEstimate}</span><span>188,14</span></p>
                    <p className="flag flag--sm">{t.sheetFlag}</p>
                  </div>
                </div>
                <figcaption id="fan-cap" className="fan__cap">
                  <span className="fan__label">{t.sheetPack}</span>
                  <span>{t.sheetCap}</span>
                </figcaption>
              </figure>
            </div>
          </div>
        </section>
      </main>

      <footer className="footer paper">
        <div className="wrap footer__grid">
          <p className="footer__brand"><span className="wordmark wordmark--small">Invoflow</span></p>
          <p className="footer__line">{t.footerLine}</p>
          <p className="footer__links">
            <Link href="/privacy">{t.footerPrivacy}</Link>
          </p>
          <p className="footer__legal">{t.tokEntity}</p>
        </div>
      </footer>
    </div>
  );
}
