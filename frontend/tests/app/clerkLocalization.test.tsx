import { isValidElement, type ReactElement, type ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { ptPT } from '@clerk/localizations';

const ClerkProvider = vi.fn(({ children }: { children: ReactNode }) => children);

vi.mock('@clerk/nextjs', () => ({
  ClerkProvider,
  useUser: () => ({ user: null, isLoaded: true, isSignedIn: false }),
  useClerk: () => ({ signOut: vi.fn() }),
}));
vi.mock('next/font/google', () => ({
  IBM_Plex_Sans: () => ({ variable: 'font-plex' }),
  Inter: () => ({ variable: 'font-inter' }),
}));

function findClerkProvider(node: ReactNode): ReactElement | null {
  if (!isValidElement(node)) return null;
  if (node.type === ClerkProvider) return node;
  const children = (node.props as { children?: ReactNode }).children;
  for (const child of Array.isArray(children) ? children : [children]) {
    const found = findClerkProvider(child);
    if (found) return found;
  }
  return null;
}

describe('Clerk sign-in and sign-up language', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it('passes the European Portuguese localization to ClerkProvider', async () => {
    vi.stubEnv('NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY', 'pk_test_placeholder');
    vi.resetModules();
    const { default: RootLayout } = await import('@/app/layout');
    const { clerkLocalization } = await import('@/lib/clerkLocalization');

    const provider = findClerkProvider(RootLayout({ children: null }));

    expect(provider).not.toBeNull();
    const localization = (provider!.props as { localization?: typeof clerkLocalization }).localization;
    expect(localization).toBe(clerkLocalization);
    expect(localization?.locale).toBe('pt-PT');
    expect(localization?.formFieldInputPlaceholder__signUpPassword).toBe('Crie uma palavra-passe');
    expect(localization?.signUp?.protectCheck?.title).toBe('A verificar o pedido');
    expect(localization?.signUp?.protectCheck?.subtitle).toBe(
      'Aguarde enquanto verificamos o pedido.',
    );
    expect(localization?.signIn?.protectCheck?.title).toBe('A verificar o pedido');
    expect(ptPT.formFieldInputPlaceholder__signUpPassword).toBeUndefined();
    expect(localization?.formFieldInputPlaceholder__password).toBe(ptPT.formFieldInputPlaceholder__password);
    expect(localization?.signUp?.continue?.title).toBe('Preencha os campos em falta');
    expect(localization?.signIn?.alternativeMethods?.getHelp?.content).not.toMatch(/ajudar-te/);
    expect(localization?.unstable__errors?.oauth_access_denied).toBe('Não autorizou o acesso à conta.');
    expect(localization?.unstable__errors?.external_account_not_found).toMatch(/Conta não encontrada/);
    expect(localization?.unstable__errors?.ticket_expired_code).toMatch(/expirou/);
    expect(localization?.unstable__errors?.ticket_invalid_code).toMatch(/já não é válida/);
    expect(localization?.unstable__errors?.too_many_unverified_identifications).toBe(
      'Há demasiadas verificações pendentes nesta conta. Remova um email por verificar.',
    );
    expect(localization?.signIn?.passkeyMfa?.subtitle).toBe(
      'A chave de acesso confirma a sua identidade. O dispositivo pode pedir a impressão digital, o rosto ou o bloqueio de ecrã.',
    );
    expect(localization?.reverification?.passwordCompromised?.subtitle__saveNewPassword).toBe(
      'A palavra-passe atual já não pode ser usada. Confirme a sua identidade para guardar a nova.',
    );
    expect(localization?.reverification?.passwordPwned?.subtitle__saveNewPassword).toBe(
      'A palavra-passe atual apareceu numa violação de dados. Confirme a sua identidade para guardar a nova.',
    );
    expect(localization?.signIn?.alternativeMethods?.getHelp?.content).toBe(
      'Se tiver dificuldade em entrar na conta, envie-nos um email e ajudamos a repor o acesso.',
    );
    expect(JSON.stringify(localization)).not.toMatch(/você/);
    expect(localization?.badge__banned).toBe('Suspensa');
    expect(localization?.reverification?.passkeyMfa?.blockButton__passkey).toBe('Usar a chave de acesso');
    expect(localization?.oauthConsent?.action__allow).toBe('Permitir');

    const signUp = readFileSync(
      path.resolve(__dirname, '../../app/sign-up/[[...sign-up]]/page.tsx'),
      'utf8',
    );
    expect(signUp).toContain('Criar conta');
  });
});
