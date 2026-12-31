export const landingCopy = {
  seo: {
    title: "Logo Vectorization | Extraia logos de PDFs e imagens",
    description:
      "Separe logos de um PDF ou imagem, ajuste o recorte e o fundo de cada marca e exporte em SVG, PNG ou PDF vetorial para tela e impressão.",
    ogTitle: "Logo Vectorization | Do arquivo ao vetor",
    ogDescription:
      "Extraia logos individuais de PDFs e imagens, remova fundos com segurança e exporte em SVG, PNG ou PDF vetorial.",
  },
  header: {
    mainNavLabel: "Navegação principal",
    howItWorks: "Como funciona",
    faq: "Perguntas",
    signIn: "Entrar",
    getStarted: "Começar grátis",
    mobileMenuLabel: "Menu",
  },
  hero: {
    title: "Extraia logos de PDFs e imagens",
    intro: "Revise os recortes, ajuste o fundo de cada marca e exporte em SVG, PNG ou PDF vetorial",
    cta: "Começar grátis",
    secondaryCta: "Entrar",
  },
  benefitsAriaLabel: "Recursos da plataforma",
  benefits: [
    {
      title: "Um arquivo, vários logos",
      text: "Revise as regiões detectadas e ajuste o recorte de cada logo",
    },
    {
      title: "Fundo por região",
      text: "Aplique transparência em lote e mantenha o fundo onde precisar",
    },
    {
      title: "Arquivos para tela e impressão",
      text: "Baixe SVG, PNG ou um PDF vetorial em lote no tamanho de página escolhido",
    },
  ],
  tagline: "A mesma marca em qualquer tamanho",
  steps: {
    heading: "Do arquivo à exportação",
    items: [
      {
        title: "Envie o arquivo",
        text: "Comece com um PDF ou uma imagem que contenha os logos.",
      },
      {
        title: "Revise as regiões",
        text: "Confira a detecção e ajuste o recorte e o fundo de cada marca.",
      },
      {
        title: "Exporte os resultados",
        text: "Baixe os logos aprovados separadamente ou em um único PDF.",
      },
    ],
  },
  faq: {
    heading: "Perguntas frequentes",
    items: [
      {
        id: "formatos",
        question: "Quais arquivos posso enviar?",
        answer: "Você pode enviar PDF, PNG, JPEG ou WebP de até 25 MiB e 20 páginas.",
      },
      {
        id: "multiplos",
        question: "Posso extrair vários logos de um PDF?",
        answer:
          "Sim. O editor mostra todas as regiões detectadas para você revisar e escolher quais marcas quer processar.",
      },
      {
        id: "fundo",
        question: "A transparência funciona em todos os arquivos?",
        answer:
          "Depende de como o fundo foi salvo. Se o sistema não conseguir separá-lo do logo com segurança, a região fica marcada para revisão.",
      },
      {
        id: "pdf",
        question: "Como funciona o PDF em lote?",
        answer:
          "Cada logo aprovado vai para uma página. Você pode escolher tamanhos de A0 a A6, em retrato ou paisagem, ou informar as medidas em milímetros.",
      },
      {
        id: "conta",
        question: "Como começo a usar minha conta?",
        answer:
          "Clique em Começar grátis para criar uma conta com email e senha ou entrar com o Google. Você acessa o editor na hora, e seus logos aprovados ficam salvos na sua biblioteca.",
      },
      {
        id: "privacidade",
        question: "Por quanto tempo meus arquivos e logos ficam guardados?",
        answer:
          "Os arquivos originais enviados permanecem por 30 dias após o último acesso (ou por 24 horas enquanto o email não for confirmado) e depois são removidos automaticamente. Os logos SVG aprovados ficam na sua biblioteca enquanto sua conta existir, e você pode excluir projetos ou toda a conta a qualquer momento.",
      },
    ],
  },
  finalCta: {
    heading: "Extraia seu primeiro logo em minutos",
    cta: "Começar grátis",
  },
  vectorScene: {
    ariaLabel: "Demonstração da separação de logomarcas",
    filename: "marcas.pdf",
    badge: "Exemplo interativo",
    separatedStatus: "4 SVGs individuais",
    groupedStatus: "4 regiões no PDF",
    toggleLabel: "Separar logos",
  },
} as const;
