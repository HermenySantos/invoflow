/**
 * The one on-screen sentence for a 429.
 * Minutes only while ceil(seconds / 60) <= 59 (up to 3540s). From 3541s the
 * sentence is hours, rounded up (ceil), minimum 1, so it never says "60 minutos"
 * and never claims a shorter wait than the real one.
 * 61s is "2 minutos". 3541s and 3600s are "cerca de 1 hora".
 * 3601s and 7200s are "cerca de 2 horas". 7201s is "cerca de 3 horas".
 */

export type RateLimitLang = 'pt' | 'en';

export type RateLimitUnit = 'seconds' | 'minutes' | 'hours';

export function rateLimitUnit(seconds: number): RateLimitUnit {
  const left = Math.max(1, Math.ceil(seconds));
  if (left < 60) return 'seconds';
  if (Math.ceil(left / 60) <= 59) return 'minutes';
  return 'hours';
}

export function rateLimitPhrase(seconds: number, lang: RateLimitLang = 'pt'): string {
  const left = Math.max(1, Math.ceil(seconds));
  const unit = rateLimitUnit(left);
  if (unit === 'seconds') {
    if (lang === 'en') {
      return left === 1
        ? 'You can try again in 1 second.'
        : `You can try again in ${left} seconds.`;
    }
    return left === 1
      ? 'Pode tentar novamente daqui a 1 segundo.'
      : `Pode tentar novamente daqui a ${left} segundos.`;
  }
  if (unit === 'minutes') {
    const minutes = Math.ceil(left / 60);
    if (lang === 'en') {
      return minutes === 1
        ? 'You can try again in 1 minute.'
        : `You can try again in ${minutes} minutes.`;
    }
    return minutes === 1
      ? 'Pode tentar novamente daqui a 1 minuto.'
      : `Pode tentar novamente daqui a ${minutes} minutos.`;
  }
  const hours = Math.max(1, Math.ceil(left / 3600));
  if (lang === 'en') {
    return hours === 1
      ? 'You can try again in about 1 hour.'
      : `You can try again in about ${hours} hours.`;
  }
  return hours === 1
    ? 'Pode tentar novamente daqui a cerca de 1 hora.'
    : `Pode tentar novamente daqui a cerca de ${hours} horas.`;
}

/** Phrases that can appear during a wait, so the notice can reserve the tallest line. */
export function rateLimitSizerPhrases(initialSeconds: number, lang: RateLimitLang = 'pt'): string[] {
  const initial = Math.max(1, Math.ceil(initialSeconds));
  const phrases = new Set<string>();
  phrases.add(rateLimitPhrase(initial, lang));
  if (initial >= 60) phrases.add(rateLimitPhrase(Math.min(initial, 3540), lang));
  phrases.add(rateLimitPhrase(Math.min(initial, 59), lang));
  return [...phrases];
}

/** Same sentence on every 429 surface. One sentence, never the backend detail. */
export function rateLimitStatus(seconds: number): string {
  return rateLimitPhrase(seconds);
}

export function rateLimitSaveStatus(seconds: number): string {
  return rateLimitPhrase(seconds);
}

export function rateLimitUploadStatus(seconds: number): string {
  return rateLimitPhrase(seconds);
}

/** Label of a dedicated retry button. Action buttons keep their own label during a wait. */
export const RATE_LIMIT_BUTTON_TEXT = 'Tentar de novo';

export const RATE_LIMIT_BUTTON_LABEL = RATE_LIMIT_BUTTON_TEXT;

export function rateLimitButton(): string {
  return RATE_LIMIT_BUTTON_TEXT;
}
