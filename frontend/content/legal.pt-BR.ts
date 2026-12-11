export const legalCopy = {
  terms: {
    metaTitle: "Termos de uso | Logo Vectorization",
    title: "Termos de uso",
    updatedAt: "Última atualização: 11 de dezembro de 2026",
    intro:
      "Estes Termos de uso regulam o acesso e o uso do serviço Logo Vectorization. Ao criar uma conta ou enviar arquivos, você concorda com as condições abaixo.",
    sections: [
      {
        heading: "1. Uso aceitável e direitos sobre o conteúdo",
        body: "Você declara possuir os direitos, autorizações ou licenças necessários sobre todos os PDFs, imagens e logomarcas enviados à plataforma. Não envie material ilícito, protegido sem autorização ou de terceiros sem permissão do titular.",
      },
      {
        heading: "2. Responsabilidade sobre a marca vetorizada",
        body: "As ferramentas automáticas de detecção, remoção de fundo e vetorização auxiliam o preparo técnico do arquivo, mas a revisão visual e a aprovação final antes da produção gráfica ou publicação são de responsabilidade do usuário.",
      },
      {
        heading: "3. Limites do plano gratuito e disponibilidade",
        body: "O plano gratuito possui limites de tamanho de arquivo (25 MiB), páginas por documento (20 páginas), regiões processadas no mês e armazenamento de ativos. Podemos suspender contas em caso de uso automatizado abusivo, tentativa de contornar cotas ou violação destes termos.",
      },
      {
        heading: "4. Retenção e encerramento",
        body: "Os arquivos originais enviados são removidos automaticamente conforme os prazos descritos na Política de privacidade. Você pode excluir projetos ou encerrar sua conta a qualquer momento nas configurações da conta.",
      },
    ],
  },
  privacy: {
    metaTitle: "Política de privacidade | Logo Vectorization",
    title: "Política de privacidade",
    updatedAt: "Última atualização: 11 de dezembro de 2026",
    intro:
      "Tratamos seus dados pessoais em conformidade com a Lei Geral de Proteção de Dados (LGPD — Lei nº 13.709/2018), coletando apenas o mínimo necessário para autenticar sua conta e processar seus arquivos.",
    sections: [
      {
        heading: "1. Dados coletados e finalidade",
        body: "Coletamos seu endereço de email, nome opcional, identificadores de autenticação (como vínculo Google OIDC quando escolhido), arquivos enviados, logos gerados e registros técnicos de segurança (como prefixo de IP truncado para prevenção de abuso e auditoria). A base legal é a execução do contrato de serviço e o cumprimento de obrigações legais de segurança.",
      },
      {
        heading: "2. Retenção de arquivos e ativos",
        body: "Os arquivos originais, prévias e inventários são mantidos por 30 dias após o último acesso ao documento (ou por 24 horas caso o email ainda não tenha sido confirmado). Logos SVG aprovados permanecem disponíveis enquanto a conta existir, dentro da cota de armazenamento. Cache de exportações para impressão expira em 7 dias e o histórico técnico de processamentos em 90 dias.",
      },
      {
        heading: "3. Operadores e transferência internacional",
        body: "Utilizamos provedores especializados de hospedagem, banco de dados, armazenamento de objetos e envio de emails transacionais. Alguns desses operadores podem processar dados fora do Brasil sob cláusulas contratuais adequadas de proteção de dados.",
      },
      {
        heading: "4. Cookies estritamente necessários",
        body: "Utilizamos apenas cookies HttpOnly estritamente necessários para manter sua sessão autenticada, proteger solicitações contra CSRF e concluir o login com Google. Não utilizamos cookies de rastreamento publicitário.",
      },
      {
        heading: "5. Direitos do titular (LGPD)",
        body: "Você pode atualizar seu nome, exportar uma cópia dos seus dados e ativos diretamente na página da conta ou solicitar a exclusão completa da conta. Após o pedido de exclusão, todos os arquivos e registros pessoais são apagados de forma irreversível em até 30 dias, respeitando o ciclo de backups do provedor.",
      },
    ],
  },
  licenses: {
    metaTitle: "Licenças de código aberto | Logo Vectorization",
    title: "Licenças e atribuições de código aberto",
    intro:
      "O Logo Vectorization utiliza bibliotecas e fontes de código aberto para processamento de PDFs, vetorização, renderização e interface web. Mantemos abaixo os avisos e termos de cada componente.",
    items: [
      {
        name: "PyMuPDF e MuPDF",
        license: "GNU AGPL-3.0 ou licença comercial Artifex",
        role: "Leitura, renderização e extração vetorial nativa de documentos PDF.",
      },
      {
        name: "VTracer",
        license: "MIT",
        role: "Traçado vetorial de imagens rasterizadas em curvas SVG.",
      },
      {
        name: "Typst",
        license: "Apache-2.0",
        role: "Composição de folhas PDF vetoriais para impressão em lote.",
      },
      {
        name: "resvg / resvg-py",
        license: "MIT / Apache-2.0",
        role: "Renderização de referência e exportação PNG de alta resolução.",
      },
      {
        name: "Pillow, NumPy, SciPy e scikit-image",
        license: "MIT-CMU / BSD-3-Clause",
        role: "Decodificação segura de imagens e métricas numéricas de qualidade.",
      },
      {
        name: "Next.js, React, Material UI e Emotion",
        license: "MIT",
        role: "Estrutura da aplicação web, acessibilidade e sistema de interface.",
      },
      {
        name: "Phosphor Icons, TanStack Query e openapi-fetch",
        license: "MIT",
        role: "Iconografia, gerenciamento de estado do servidor e cliente HTTP tipado.",
      },
      {
        name: "Geist Font",
        license: "SIL Open Font License 1.1 (OFL-1.1)",
        role: "Família tipográfica principal da interface.",
      },
    ],
  },
  pricing: {
    metaTitle: "Planos e preços | Logo Vectorization",
    title: "Planos e limites",
    subtitle: "Comece gratuitamente. Planos profissionais com maior volume e 600 DPI estão em preparação.",
    freePlan: {
      name: "Plano Gratuito",
      price: "R$ 0 / mês",
      features: [
        "Até 50 regiões vetorizadas por mês",
        "Arquivos PDF, PNG, JPEG e WebP de até 25 MiB (20 páginas)",
        "200 MiB para guardar logos SVG aprovados",
        "Exportação SVG, PNG e PDF para impressão até 300 DPI",
        "Retenção de arquivos originais por 30 dias após o último acesso",
      ],
      cta: "Começar grátis",
    },
    proPlaceholder: {
      name: "Plano Profissional (em breve)",
      description:
        "Maior cota mensal, exportação a 600 DPI e fila prioritária serão disponibilizados após o lançamento público.",
    },
  },
} as const;
