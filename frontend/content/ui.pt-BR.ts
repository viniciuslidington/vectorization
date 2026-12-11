export const uiCopy = {
  dropzone: {
    defaultTitle: "Arraste e solte um arquivo aqui",
    defaultSubtitle: "PDF, PNG, JPEG ou WebP",
    defaultButton: "Escolher arquivo",
    singleFileError: "Envie um arquivo por vez.",
    invalidTypeError: "Formato inválido. Envie PDF, PNG, JPEG ou WebP.",
    tooLargeError: "O arquivo excede o limite de tamanho permitido.",
  },
  logoTile: {
    surfaceGroupLabel: "Fundo de visualização",
    surfaces: {
      checker: "Xadrez",
      light: "Claro",
      dark: "Escuro",
    },
    exportAction: "Exportar",
  },
  projectCard: {
    logosCount: (count: number) => (count === 1 ? "1 logo" : `${count} logos`),
    documentsCount: (count: number) => (count === 1 ? "1 arquivo" : `${count} arquivos`),
    rename: "Renomear",
    delete: "Excluir",
    open: "Abrir projeto",
  },
  confirmDialog: {
    cancel: "Cancelar",
    confirm: "Confirmar",
    processing: "Processando…",
  },
  toast: {
    undo: "Desfazer",
    close: "Fechar aviso",
  },
  disclosure: {
    showAdvanced: "Modo avançado",
    hideAdvanced: "Ocultar modo avançado",
  },
} as const;
