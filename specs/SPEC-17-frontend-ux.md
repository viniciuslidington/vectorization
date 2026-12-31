# SPEC-17: Front-end, UI e UX do produto

Status: proposta · Eixo E · Fases F4a (paralela) e F4b · Depende de SPEC-13, SPEC-15 e SPEC-16 para F4b

## 1. Objetivo e público

O produto atende **dois públicos com o mesmo fluxo**:

- **Uso ocasional** (pequenos negócios, leigos): quer enviar um arquivo e sair com o logo pronto em poucos cliques, sem jargão.
- **Uso profissional** (gráficas, designers): envia muitos arquivos, ajusta recortes com precisão, exporta em tamanhos de impressão e volta à biblioteca para reexportar.

Princípio: **um fluxo simples por padrão, com controles avançados por divulgação progressiva**. O usuário ocasional nunca precisa ver DPI, estratégia ou métricas. O profissional chega a eles em um clique e a preferência fica salva.

## 2. Não-objetivos

- Trocar de framework. Continuamos com Next.js 16, React 19 e **export estático**.
- Internacionalização completa (só centralizar os textos).
- App mobile nativo. O editor deve funcionar a partir de 320 px, mas o uso primário é desktop.

## 3. Decisões de base

| Tema | Decisão | Motivo |
|---|---|---|
| Build | Mantém `output: "export"` | A autenticação vive na API (cookie no host da API, SPEC-13 §3), então um servidor Next não teria acesso ao cookie. O CDN estático é simples, barato e já tem CSP |
| Rotas dinâmicas | Por **query string** (`/app/projeto?id=…`), porque o export estático não gera páginas para IDs desconhecidos | Evita um servidor só para roteamento |
| UI kit | **Mantém o MUI 9** como base de primitivos acessíveis, com um **tema completo** e **componentes de produto próprios** em `frontend/ui/` | O MUI já está integrado e testado (foco, teclado, 320 px). Trocar por Tailwind/shadcn custaria uma reescrita sem ganho de UX. O problema atual é a falta de tokens e de composição, não a biblioteca |
| Estilos | Tokens como CSS variables (gerados do tema MUI com `cssVariables: true`). O CSS por feature passa a usar só tokens. Fim de cores e medidas soltas | Um único sistema visual |
| Dados do servidor | **TanStack Query** para cache, revalidação, polling e mutações | Substitui o estado de servidor espalhado em `useState` no `Workbench` |
| Tipos da API | Gerados do OpenAPI `/v2` (`openapi-typescript`) + cliente fino (`openapi-fetch`) | Acaba com a divergência dos tipos escritos à mão em `lib/api.ts` |
| Ícones e fonte | Phosphor e Geist (mantidos) | Já licenciados e documentados no ADR-006 |

## 4. Arquitetura de informação

```
/                       Landing (indexável)
/precos                 (placeholder até a spec de cobrança, oculto do menu)
/entrar  /cadastro  /recuperar-senha  /redefinir-senha?token  /verificar-email?token
/termos  /privacidade
/app                    Início: "Novo arquivo" + projetos recentes + uso do plano
/app/projetos           Biblioteca: lista e busca de projetos
/app/projeto?id=        Projeto: documentos, logos aprovados e histórico de jobs
/app/editor?doc=        Editor: regiões → processar → resultados/exportar
/app/logos              Todos os logos aprovados (grade), com exportação rápida
/app/conta              Perfil, senha, Google, sessões, exportar dados, excluir conta
```

O app shell (tudo em `/app/*`) tem: barra lateral recolhível (Início, Projetos, Logos), cabeçalho com busca e menu do usuário, indicador de uso do plano e uma área de conteúdo. No mobile, a barra lateral vira uma gaveta.

## 5. Requisitos

### UX-01: Design system (`frontend/ui/`)

- **Tokens**: cor (com escala neutra, primária, sucesso, aviso e erro, todos com contraste AA garantido), tipografia (a escala atual `heading-*`, `body-*` e `caption-*` formalizada), espaçamento (escala de 4 px), raio, sombra, `z-index` e movimento (com `prefers-reduced-motion`).
- **Componentes de produto** compostos sobre o MUI: `AppShell`, `PageHeader`, `EmptyState`, `FileDropzone`, `ProjectCard`, `LogoTile` (preview sobre xadrez, claro ou escuro), `StatusBadge` (aprovado, revisão, falhou, processando), `UsageMeter`, `ConfirmDialog`, `Toast` (feedback de ações), `Disclosure` (modo avançado), `KeyboardHint`.
- **Documentação viva**: página `/app/dev/ui` só em dev (pastas com `_` são privadas no App Router e não viram rota), ou Storybook se a equipe preferir, mostrando cada componente e estado.
- **Tema escuro**: tokens prontos, mas ativação opcional (não bloqueia o lançamento).

### UX-02: Camada de dados

- `frontend/lib/api/`: o cliente gerado do OpenAPI, configurado com `credentials: "include"`, cabeçalho `X-CSRF-Token` e `Idempotency-Key` nas mutações que o exigem.
- **Interceptor de sessão**: em `401 TOKEN_EXPIRED`, chama `POST /v2/auth/refresh` **uma única vez por vez** (single-flight compartilhado entre requests concorrentes e entre abas via `BroadcastChannel`) e repete a request original. O mesmo vale para `AUTH_REQUIRED`, porque o navegador descarta o cookie de acesso expirado e a API deixa de responder `TOKEN_EXPIRED`. Se o refresh falhar, ou em `SESSION_REVOKED`, limpa o cache e redireciona para `/entrar?voltar=<rota atual>`.
- **Mensagens de erro**: a tabela de códigos para texto sai de `lib/api.ts` e vai para `frontend/content/errors.pt-BR.ts`, com tipos que obrigam a cobrir todo código do OpenAPI.
- Hooks por domínio: `useSession`, `useProjects`, `useDocument`, `useSelection`, `useJob` (polling com backoff, SPEC-16 PROC-06), `useAssets`, `useExport` e `useUsage`.

### UX-03: Autenticação

- As páginas `/entrar` e `/cadastro` têm botão **"Continuar com Google"** em destaque, um separador "ou" e o formulário de email e senha. Os links entre elas são claros.
- No cadastro: indicador de força da senha (com regra mínima de 10 caracteres explicada em linguagem simples), aceite dos termos (link) e nenhum campo além de email, senha e nome opcional.
- Depois do cadastro, o usuário vai direto para `/app` com uma faixa "Confirme seu email para liberar exportações para impressão" e a opção de reenviar (SPEC-13 AUTH-07).
- Login e recuperação nunca revelam se o email existe ("Se houver uma conta com este email, enviamos um link"). O cadastro informa conflito com link para entrar ou recuperar a senha, conforme a troca documentada na SPEC-13 AUTH-02.
- Gerenciadores de senha funcionam: `autocomplete="email"`, `current-password` e `new-password`.
- Rota protegida sem sessão vai para `/entrar?voltar=…`, e, depois do login, o usuário volta para onde estava.
- O diálogo atual de chave de acesso (`login-dialog.tsx`) e o `editor-access.tsx` são removidos.

### UX-04: Landing

- Ela se torna **indexável** (`robots` liberado em prod) e ganha metadados, Open Graph e um `sitemap.xml` estático.
- O CTA principal é **"Começar grátis"** (→ `/cadastro`), e o secundário é "Entrar".
- O FAQ sobre "chave de acesso" é atualizado para falar de conta, retenção e privacidade, coerente com a SPEC-15 LIB-07.
- Meta Lighthouse: ≥ 90 em performance, acessibilidade, boas práticas e SEO.
- A demonstração interativa existente (`interactive-grid`, `vector-scene`) é mantida.

### UX-05: Início e biblioteca

- `/app` (Início): uma **zona de soltar arquivo** grande ("Arraste um PDF ou imagem"), os 6 projetos recentes e o medidor de uso do mês.
- **Primeiro uso** (sem projetos): estado vazio com três passos ilustrados e um link "Testar com um arquivo de exemplo", que carrega um fixture sintético.
- `/app/projetos`: grade ou lista com miniatura, nome, quantidade de logos e data, além de busca, renomear e excluir (com desfazer via toast por 10 s, porque a exclusão é lógica na SPEC-15).
- `/app/projeto?id=`: os documentos do projeto (com status `processando`, `pronto` ou `arquivado — reenviar para reprocessar`), uma grade de logos aprovados e o histórico de processamentos.
- `/app/logos`: todos os logos, com filtros por projeto e exportação rápida (SVG, PNG ou impressão) direto do card.

### UX-06: Editor decomposto

O `Workbench` atual (426 linhas, cerca de 20 `useState`) é reorganizado sem perder comportamento:

```
features/editor/
  editor-page.tsx          # lê ?doc=, carrega via useDocument, compõe as áreas
  state/
    editor-machine.ts      # estado da UI como redutor ou máquina explícita:
                           #   upload → inspecting → editing → processing → results
    selection-draft.ts     # edição local de regiões + salvar com revisão
  areas/
    page-canvas.tsx        # prévia + regiões + desenho de recorte (atual source-panel)
    regions-sidebar.tsx    # lista de regiões, fundo, habilitar
    processing-panel.tsx   # progresso por região com estágio
    results-panel.tsx      # aprovados, revisão, falhas e ações
    export-drawer.tsx      # SVG/PNG/PDF, tamanho, margem, contorno
```

- O **estado do servidor** (documento, seleção, job e assets) vem do TanStack Query. O **estado da UI** (passo, região focada, rascunho e painel aberto) fica na máquina de estados. Nenhum dado do servidor é duplicado em `useState`.
- A URL reflete o contexto: `?doc=…&job=…&regiao=…`. Um reload retoma exatamente o ponto em que o usuário estava, o que **corrige a perda de trabalho atual**.
- Os 15 cenários de `editor.spec.ts` são portados primeiro, como rede de segurança, antes da refatoração.

### UX-07: Modo simples e modo avançado

| Elemento | Simples (padrão) | Avançado (toggle salvo no perfil) |
|---|---|---|
| Regiões | Todas as detectadas vêm marcadas; o usuário desmarca ou desenha | Mais divisão, mesclagem e coordenadas numéricas |
| Fundo | "Manter fundo" / "Fundo transparente" | Política por região, incluindo `needs_review` |
| Resultado | Selo "Aprovado" ou "Precisa de revisão" com explicação em uma frase | Métricas (SSIM, IoU, topologia, Delta E), estratégia e proveniência |
| Exportação | Botões "Baixar SVG", "Baixar PNG" e "Para impressão…" com presets (A4, A3, A2, cartão de visita) | Tamanho livre em mm, margem, DPI (150/300/600 conforme o plano), contorno branco ou preto |
| Edição | Desfazer/refazer simples | Histórico de revisões (SPEC-15 LIB-04) e atalhos de teclado (`?` mostra a lista) |

### UX-08: Processamento e feedback

- O modal atual de processamento vira um **painel não bloqueante** com progresso por região e estágio ("Separando o logo", "Vetorizando", "Conferindo qualidade"), e permite continuar navegando.
- Ao terminar com a aba em segundo plano, o título da aba muda e uma notificação do navegador aparece, se o usuário tiver permitido.
- **Explicação dos resultados em linguagem simples** (mantendo e expandindo a lógica atual de `labels.ts`):
  - "Precisa de revisão: o fundo não pôde ser separado com segurança. Tente 'Manter fundo' ou ajuste o recorte."
  - "Não aprovado: o vetor ficou 94% parecido com o original; exigimos 95%."
- Os botões de recuperação continuam ("Voltar aos ajustes", "Solicitar transparência" e "Manter fundo").

### UX-09: Exportação na UI

- `export-drawer.tsx` usa a API de exports assíncronos (SPEC-16 DLV-01): mostra "Gerando…" com progresso, dispara o download automaticamente quando fica pronto e mantém a pré-visualização da folha com margens (já existente).
- **Exportar de novo sem reprocessar**: a partir da biblioteca, com o mesmo drawer.
- Quando há bloqueio por cota ou email não verificado, o drawer explica o motivo e a ação ("Confirme seu email" ou "Limite do mês atingido, renova em 1º/jan"), nunca com um erro genérico.

### UX-10: Conta

`/app/conta` tem:

- nome;
- email (com status de verificação);
- senha (definir ou alterar);
- Google (vincular ou desvincular, conforme a regra da AUTH-10);
- sessões ativas com "sair deste dispositivo" e "sair de todos";
- uso do plano;
- "Baixar meus dados";
- "Excluir conta", com confirmação por digitação do email e reautenticação.

### UX-11: Acessibilidade e qualidade

- Alvo de **WCAG 2.1 AA**. O padrão atual é preservado: foco gerenciado entre passos, editor operável por teclado, layout funcional a 320 px e contraste preservado em fundos escuros.
- O canvas de regiões tem uma alternativa por teclado: lista de regiões e campos numéricos, como já existe.
- Testes:
  - `@axe-core/playwright` em todas as páginas;
  - Playwright para autenticação, biblioteca, editor (cenários portados) e exportação;
  - uma meta de performance para o app de TTI < 2,5 s em 4G simulado para `/app`;
  - um orçamento de bundle por rota (falha no CI se `/app/editor` passar de 300 KB gzip de JS).
- Textos centralizados em `frontend/content/*.pt-BR.ts`, sem strings de UI soltas em componentes (regra de lint ou revisão).

## 6. Fluxos principais (para validar com protótipo)

**Ocasional, primeiro uso:**
1. `/` → "Começar grátis".
2. Cadastro com Google.
3. `/app` vazio → solta o PDF.
4. Editor com regiões marcadas → "Vetorizar".
5. Progresso.
6. Resultados → "Baixar SVG".

Meta: **≤ 6 cliques** do cadastro ao primeiro download.

**Profissional, retorno:**
1. `/entrar` (sessão ainda válida pelo refresh → cai direto em `/app`).
2. `/app/logos` → filtra por projeto.
3. "Para impressão…" → A2, 10 mm de margem, 600 DPI.
4. O download chega via export assíncrono, sem reprocessar.

## 7. Aceitação

- Gates F4a e F4b do roadmap.
- Os cenários atuais do Playwright, portados, verdes. Novos cenários de autenticação, biblioteca, retomada após reload e exportação assíncrona verdes.
- Axe sem violações `serious`/`critical`. Lighthouse da landing ≥ 90 nas quatro categorias.
- Teste de usabilidade moderado com pelo menos 5 pessoas (3 ocasionais e 2 profissionais) antes do lançamento público. Os achados críticos são corrigidos.

## 8. Deixado para quem implementar

- A escolha entre um redutor simples e XState para a máquina do editor.
- A escolha entre Storybook e uma página interna de componentes.
- A direção visual final (paleta e ilustrações). A recomendação é passar pela skill de design e por um protótipo navegável antes de F4b.
