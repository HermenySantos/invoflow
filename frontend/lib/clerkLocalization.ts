import { ptPT } from '@clerk/localizations';

/**
 * European Portuguese for Clerk, with the strings pt-PT still leaves in English.
 * Page headings such as "Criar conta" stay in the sign-up page, outside Clerk.
 */
const protectCheck = {
  loading: 'A carregar…',
  retryButton: 'Tentar de novo',
  subtitle: 'Aguarde enquanto verificamos o pedido.',
  title: 'A verificar o pedido',
};

export const clerkLocalization = {
  ...ptPT,
  locale: 'pt-PT' as const,
  formFieldInputPlaceholder__signUpPassword: 'Crie uma palavra-passe',
  formFieldInputPlaceholder__backupCode: 'Introduza o código de recuperação',
  formFieldLabel__backupCode: 'Código de recuperação',
  actionBlocked: {
    title: 'Não foi possível concluir este pedido',
    subtitle: 'Por segurança, este pedido não foi concluído.',
    traceIdLabel: 'Referência',
  },
  signIn: {
    ...ptPT.signIn,
    protectCheck,
    alternativeMethods: {
      ...ptPT.signIn?.alternativeMethods,
      blockButton__backupCode: 'Utilize um código de recuperação',
      getHelp: {
        ...ptPT.signIn?.alternativeMethods?.getHelp,
        content:
          'Se tiver dificuldade em entrar na conta, envie-nos um email e ajudamos a repor o acesso.',
      },
    },
    backupCodeMfa: {
      ...ptPT.signIn?.backupCodeMfa,
      title: 'Introduza um código de recuperação',
    },
    passkeyMfa: {
      title: 'Use a sua chave de acesso',
      subtitle:
        'A chave de acesso confirma a sua identidade. O dispositivo pode pedir a impressão digital, o rosto ou o bloqueio de ecrã.',
    },
    passwordPwned: {
      title: 'Esta palavra-passe foi comprometida numa violação de dados. Escolha outra por segurança.',
    },
    enterpriseSSO: {
      ...(ptPT.signIn?.enterpriseSSO ?? {}),
      formButtonPrimary: 'Continuar com SSO',
    },
    emailLink: {
      ...ptPT.signIn?.emailLink,
      verifiedTransferable: {
        title: 'Email verificado',
        subtitle: 'Volte ao separador original para continuar',
      },
    },
    ssoBypass: {
      actionLink: 'Não pode usar o SSO?',
      notice: 'A organização exige início de sessão único. Continuar sem ele fica registado.',
      code: {
        title: 'Verifique o seu email',
        subtitle: 'para continuar em {{applicationName}}',
        resendButton: 'Não recebeu um código? Reenviar',
      },
    },
  },
  signUp: {
    ...ptPT.signUp,
    protectCheck,
    continue: {
      ...ptPT.signUp?.continue,
      title: 'Preencha os campos em falta',
    },
  },
  reverification: {
    ...ptPT.reverification,
    passkeyMfa: {
      title: 'Verificação necessária',
      subtitle:
        'A chave de acesso confirma a sua identidade. O dispositivo pode pedir a impressão digital, o rosto ou o bloqueio de ecrã.',
      blockButton__passkey: 'Usar a chave de acesso',
    },
    passwordCompromised: {
      ...(ptPT.reverification?.passwordCompromised ?? {}),
      title: 'Palavra-passe comprometida',
      subtitle__saveNewPassword:
        'A palavra-passe atual já não pode ser usada. Confirme a sua identidade para guardar a nova.',
    },
    passwordPwned: {
      ...(ptPT.reverification?.passwordPwned ?? {}),
      title: 'Palavra-passe comprometida',
      subtitle__saveNewPassword:
        'A palavra-passe atual apareceu numa violação de dados. Confirme a sua identidade para guardar a nova.',
    },
    resetPassword: {
      ...(ptPT.reverification?.resetPassword ?? {}),
      title: 'Definir nova palavra-passe',
      formButtonPrimary: 'Continuar',
    },
    resetPasswordAlternativeMethods: {
      ...(ptPT.reverification?.resetPasswordAlternativeMethods ?? {}),
      blockButton__resetPassword: 'Repor a palavra-passe',
      label__alternativeMethods: 'Ou verifique com outro método',
    },
    resetPasswordCode: {
      ...(ptPT.reverification?.resetPasswordCode ?? {}),
      formTitle: 'Código para repor a palavra-passe',
      resendButton: 'Não recebeu um código? Reenviar',
      subtitle__saveNewPassword_email:
        'Introduza o código enviado para o seu email para guardar a nova palavra-passe',
      subtitle__saveNewPassword_phone:
        'Introduza o código enviado para o seu telemóvel para guardar a nova palavra-passe',
      title__saveNewPassword_email: 'Verifique o seu email',
      title__saveNewPassword_phone: 'Verifique o seu telemóvel',
    },
  },
  unstable__errors: {
    ...ptPT.unstable__errors,
    action_blocked:
      'Não foi possível concluir esta ação. Tente de novo mais tarde ou contacte o suporte se continuar.',
    form_password_matches_identifier:
      'A palavra-passe não pode ser igual ao email, ao telemóvel ou ao nome de utilizador. Escolha outra.',
    protect_check_execution_failed: 'A verificação não terminou. Tente de novo.',
    protect_check_invalid_script:
      'Não foi possível carregar a verificação. Contacte o suporte se continuar.',
    protect_check_invalid_sdk_url: 'A verificação não pôde começar. Contacte o suporte.',
    protect_check_required:
      'Este início de sessão precisa de uma verificação extra que não pode ser mostrada aqui. Tente de novo ou use outro método.',
    protect_check_script_load_failed:
      'Não foi possível carregar a verificação. Pode ser a rede ou uma política que bloqueia o script. Tente de novo ou contacte o suporte.',
    protect_check_timed_out: 'A verificação não terminou a tempo. Tente de novo.',
    protect_check_unsupported_environment:
      'A verificação não é suportada neste ambiente. Continue num browser normal ou contacte o suporte.',
    signup_rate_limit_exceeded: 'Demasiados pedidos. Tente de novo daqui a pouco.',
    something_went_wrong: 'Algo correu mal. Tente de novo.',
    too_many_requests: 'Demasiados pedidos. Tente de novo daqui a pouco.',
    oauth_access_denied: 'Não autorizou o acesso à conta.',
    external_account_not_found: 'Conta não encontrada. Crie uma conta ou entre com outra.',
    ticket_expired_code: 'Esta ligação expirou. Comece de novo ou peça uma nova ligação.',
    ticket_invalid_code: 'Esta ligação já não é válida ou já foi usada. Comece de novo ou peça uma nova ligação.',
    too_many_unverified_identifications:
      'Há demasiadas verificações pendentes nesta conta. Remova um email por verificar.',
    sso_bypass_domain_not_served:
      'Este membro não foi adicionado porque o email não está coberto por uma ligação.',
  },
  badge__banned: 'Suspensa',
  badge__deprovisioned: 'Desativada',
  identityPreviewEditButton__emailAddress: 'Editar o email',
  identityPreviewEditButton__identifier: 'Editar o identificador',
  identityPreviewEditButton__phoneNumber: 'Editar o telemóvel',
  oauthConsent: {
    action__allow: 'Permitir',
    action__deny: 'Recusar',
    clientIdentity: {
      dynamic: '{{applicationName}} registou-se sozinha, por isso o nome e o logótipo não estão verificados.',
      metadataDocument: 'Dados publicados por {{metadataHost}}.',
    },
    offlineAccessNotice: ' A sessão mantém-se até terminar sessão ou revogar o acesso.',
    redirectNotice: 'Se permitir o acesso, esta aplicação redireciona para {{domainAction}}.',
    redirectUriModal: {
      subtitle: 'Confirme que confia em {{applicationName}} e que este URL lhe pertence.',
      title: 'URL de redirecionamento',
    },
    scopeList: {
      privateMetadata:
        'Os metadados privados definidos por {{applicationName}}, que podem incluir informação sensível',
      title: 'Isto permite a {{applicationName}} aceder a:',
    },
    subtitle: 'quer aceder a {{applicationName}} em nome de {{identifier}}',
    viewFullUrl: 'Ver o URL completo',
    warning:
      'Confirme que confia em {{applicationName}} ({{domainAction}}). Pode estar a partilhar dados sensíveis com este site ou aplicação.',
  },
};
