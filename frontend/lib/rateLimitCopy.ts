/**
 * The one on-screen sentence for a 429 (Marketing Lead, 5 Dec).
 * Rounded so the wait we show is never shorter than the real one, except hours,
 * which are the nearest hour and say "cerca de". 3601 s is "cerca de 1 hora".
 * No "s" abbreviation and no "(s)" plurals.
 */

export function rateLimitPhrase(seconds: number): string {
  const left = Math.max(1, Math.ceil(seconds));
  if (left < 60) {
    return left === 1
      ? 'Pode tentar novamente daqui a 1 segundo.'
      : `Pode tentar novamente daqui a ${left} segundos.`;
  }
  if (left < 3600) {
    const minutes = Math.ceil(left / 60);
    return minutes === 1
      ? 'Pode tentar novamente daqui a 1 minuto.'
      : `Pode tentar novamente daqui a ${minutes} minutos.`;
  }
  const hours = Math.max(1, Math.round(left / 3600));
  return hours === 1
    ? 'Pode tentar novamente daqui a cerca de 1 hora.'
    : `Pode tentar novamente daqui a cerca de ${hours} horas.`;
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

/** Visible label of a button during a 429 wait. The line above it carries the time. */
export const RATE_LIMIT_BUTTON_TEXT = 'Tentar de novo';

/** Accessible name: the plain label, with no ticking seconds and no extra hint. */
export const RATE_LIMIT_BUTTON_LABEL = RATE_LIMIT_BUTTON_TEXT;

/** What a sighted user reads on the waiting button. */
export function rateLimitButton(): string {
  return RATE_LIMIT_BUTTON_TEXT;
}
