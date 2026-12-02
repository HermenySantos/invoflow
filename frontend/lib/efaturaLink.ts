/** PT-PT copy for a receipt linked to an e-Fatura document. The import does not copy AT figures. */

export const EFATURA_COPY_REFUSED = [
  'Este recibo não tem um documento do e-Fatura ligado. Nada foi copiado.',
  'Este documento do e-Fatura não está ligado a um recibo. Nada foi copiado.',
  'O recibo está oculto. Os valores da AT não foram copiados.',
  'O documento do e-Fatura não tem totais. Nada foi copiado.',
] as const;

export function efaturaLinkWarning(outcome: string): string {
  if (outcome === 'linked_hidden') {
    return 'Este recibo está ligado a um documento do e-Fatura e continua oculto. A importação não o restaurou nem copiou os valores, o nome do fornecedor ou o número da fatura da AT.';
  }
  return 'Este recibo está ligado a um documento do e-Fatura. A importação não copiou os valores, o nome do fornecedor nem o número da fatura da AT.';
}

export const EFATURA_COPY_BUTTON = 'Copiar dados do e-Fatura para este recibo';
