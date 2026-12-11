# Revisão de arquitetura para lançamento como produto web

Data: 2026-12-11 · Base: `6bd4c57` · Status: proposta para revisão

Este documento descreve o estado atual do repositório do ponto de vista de um **produto web multiusuário** e lista o que precisa mudar. O plano de execução está em [01-roadmap.md](01-roadmap.md) e os requisitos detalhados estão nas specs SPEC-13 a SPEC-19.

## 1. Resumo executivo

O repositório tem duas partes com maturidades muito diferentes.

| Parte | Maturidade | Veredito |
|---|---|---|
| Motor de vetorização (`core`, `ingestion`, `detection`, `isolation`, `extraction`, `tracing`, `geometry`, `evaluation`, `pipeline`) | Alta. Contratos v1 congelados, 280 testes, gates de qualidade medidos, workers em sandbox (Landlock + seccomp / Seatbelt) | **Preservar.** Nenhuma spec de produto altera o motor |
| Camada de produto (`product/`) | Protótipo para **um único dono**: chave de acesso compartilhada, workspaces anônimos de 1 h, limites globais minúsculos | **Reestruturar.** Faltam o modelo de usuário, a persistência, os módulos e as migrações |
| Front-end (`frontend/`) | Editor funcional e acessível, testado com Playwright, mas tudo numa única tela, com estado só em memória e sem navegação de produto | **Evoluir.** Precisa de app shell, conta, biblioteca, design system e quebra do `workbench.tsx` |
| Infra | Vercel Services + Daemon + Neon, com artefatos em `bytea` | **Migrar.** Daemon só roda em Production, há limite de duração por Function e os blobs ficam no Postgres |

**Bloqueadores de lançamento** (detalhados na SPEC-19; adiados junto com o lançamento, ver a [pendência no roadmap](01-roadmap.md#pendência-lançamento-adiado)):

1. **Licença do PyMuPDF/MuPDF (AGPL-3.0).** Num serviço acessível pela rede, a AGPL exige oferecer aos usuários o código-fonte correspondente da aplicação. Antes de abrir ao público, é preciso **adquirir a licença comercial da Artifex** ou **publicar o produto sob AGPL**. Trocar o PyMuPDF é inviável no curto prazo, porque a extração nativa (M04) depende dele. Fonte: [ADR-006](../adr/ADR-006-local-worker-security.md#dependency-and-artifact-terms).
2. **Sandbox no host de produção.** A API e o worker se recusam a iniciar sem Landlock ABI ≥ 3 e seccomp. Isso restringe os provedores (ver [ADR-011](../adr/ADR-011-hosting.md)).
3. **Revisão de segurança de produto**, que o próprio SPEC-11 exige antes do deploy público.

## 2. Mapa do sistema atual

```mermaid
flowchart LR
  subgraph Browser
    L[Landing /] --> M[/mesa — Workbench/]
  end
  subgraph Vercel
    W[web: Next static export]
    A[api: FastAPI container]
    D[daemon: product.worker]
  end
  N[(Neon Postgres<br/>vec_* + bytea)]
  M -- "cookie de sessão (chave compartilhada)<br/>+ Bearer de workspace" --> A
  A --> N
  D -- "poll 2s" --> N
  A & D --> E[Motor + workers em sandbox]
```

### 2.1 Back-end (`src/logo_vectorization/product/`)

| Aspecto | Como está | Problema para o produto |
|---|---|---|
| **Autenticação** | `VECTORIZATION_ACCESS_KEY` única → cookie opaco `__Host-vectorization` de 8 h (`auth.py`, `database/sessions.py`). Máximo de 32 sessões no total | Não existe usuário. Todos compartilham a mesma chave, e não há cadastro, recuperação de senha nem revogação individual |
| **Autorização** | Cada aba cria um *workspace* (`POST /v1/workspaces`) e recebe um Bearer de 43 caracteres guardado em memória. O dono é o hash do token | O token se perde num reload. Não há vínculo com uma pessoa nem histórico |
| **Capacidade** | `Registry`: 32 workspaces e 6 documentos **globais**. `job_model`: `MAX_JOBS=8`, `MAX_ACTIVE_JOBS=4` **globais** | Com dez usuários simultâneos o serviço já responde `429 CAPACITY` |
| **Persistência** | Duas implementações paralelas: em memória (`state.py`, `jobs.py`) e Postgres (`database/*`). O schema é um `CREATE TABLE IF NOT EXISTS` executado no startup | Comportamento duplicado e sem migrações. Mudar o schema em produção é arriscado |
| **Blobs** | Uploads, previews, inventários e SVGs ficam em `bytea` (`vec_artifact`, `vec_chunk`, `vec_result.asset`) | Faz o banco crescer, encarece backup e esgota o limite de conexões e de memória do Neon |
| **Fila** | `DbJobs.advance()` processa uma região por chamada. O daemon faz polling a cada 2 s. No Preview, o navegador chama `POST /v1/jobs/{id}/advance` | Não tem lease nem heartbeat, então um job pode ficar preso se o worker morrer. Também não há justiça entre usuários nem retry controlado |
| **Exports** | Render de impressão (PDF/PNG/SVG em mm) acontece de forma síncrona dentro da request e é refeito a cada download | Um A2 a 300 DPI leva cerca de 18 s (ver [backend-remodeling](../backend-remodeling.md)). Isso estoura o limite de Function e desperdiça CPU |
| **Configuração** | `environ[...]` espalhado em `api.py`, `worker.py` e `scripts/dev.mjs` | Não há validação central nem perfis por ambiente |
| **Camada de aplicação** | Já começou: `application/ports.py`, `documents.py`, `exports.py` (commit `6bd4c57`) | É uma boa base. Vale continuar nessa direção |
| **Observabilidade** | `--no-access-log`, sem métricas e sem tracing | Sem isso não dá para operar nem medir SLO |

Pontos fortes que devem ser mantidos:

- Erros tipados (`ApiError`, `StageError`) com mapeamento HTTP central (`http/policy.py`).
- Recurso alheio é indistinguível de recurso ausente (404). Esse padrão deve continuar.
- Idempotência de jobs e conflito de revisão de seleção (409).
- Upload em partes, limites de bytes por stream e verificação de `Origin`.
- Sandbox por chamada nativa e `check_worker_sandbox()` no startup.

### 2.2 Front-end (`frontend/`)

| Aspecto | Como está | Problema para o produto |
|---|---|---|
| **Rotas** | `/` (landing) e `/mesa` (editor). O estado da tela fica em `?tela=resultados` | Não existem dashboard, biblioteca, conta nem páginas de autenticação |
| **Estado** | `Workbench` com 426 linhas e cerca de 20 `useState`. Token, documento e job ficam só em memória | Um reload perde todo o trabalho. O componente é difícil de testar e de evoluir |
| **Camada HTTP** | `lib/api.ts`: tipos escritos à mão, mensagens de erro em pt-BR embutidas e `Authorization: Bearer` | Os tipos divergem do OpenAPI sem aviso. Não há refresh de sessão nem cache de dados |
| **UI** | MUI 9 + Emotion + CSS por feature (`workspace.css`, `results.css`, `landing.css`), Geist, Phosphor e um tema mínimo (`app/theme.ts`) | Não há tokens documentados nem biblioteca de componentes própria. Existem dois sistemas de estilo misturados |
| **Fluxo** | Upload → ajuste → processar → exportar, numa página única com quatro passos | Bom para o usuário ocasional, mas falta modo avançado, histórico e reprocessamento |
| **Polling** | `use-job-polling.ts` consulta a cada 400 ms | Gera carga desnecessária em escala |
| **Textos** | pt-BR fixo no código | Bloqueia uma futura internacionalização. Aceitável no lançamento se a extração for centralizada |
| **SEO** | `robots: { index: false }` | A landing precisa ser indexável |
| **Build** | `output: "export"` (estático) | **Mantém-se.** A autorização fica toda na API, e o cookie fica no domínio da API (ver SPEC-13 e SPEC-17) |
| **Testes** | 19 cenários Playwright (editor, landing, hosted) | Boa base. Precisam cobrir autenticação e biblioteca |

### 2.3 Infra e operação

- **Vercel**: o daemon só existe em Production. No Preview, o processamento depende de o navegador chamar `/advance`. Cada inspeção ou export precisa caber na duração máxima de uma Function.
- **Neon** guarda tudo, inclusive os binários.
- **CI** (`.github/workflows/ci.yml`): lint, tipos, testes Python com Postgres e Playwright. Faltam deploy automatizado, migrações, scan de dependências e imagem versionada.
- O `Dockerfile` raiz (estático + API num container) já serve de base para hospedagem em container.

## 3. Lacunas por eixo

| Eixo | Lacunas principais | Spec |
|---|---|---|
| **Identidade** | Contas, senha, Google, JWT, refresh, verificação de email, recuperação, logout global, exclusão de conta | [SPEC-13](../../specs/SPEC-13-identity.md) |
| **Arquitetura do back-end** | Módulos por domínio, configuração central, migrações, uma única implementação de persistência, pool de conexões | [SPEC-14](../../specs/SPEC-14-backend-architecture.md) |
| **Biblioteca e armazenamento** | Projetos, histórico, object storage, retenção, cotas por usuário e ganchos para cobrança futura | [SPEC-15](../../specs/SPEC-15-library-storage.md) |
| **Processamento e entrega** | Fila com lease, justiça entre usuários, cancelamento efetivo, progresso, exports assíncronos com cache | [SPEC-16](../../specs/SPEC-16-processing-delivery.md) |
| **UI/UX** | App shell, autenticação, dashboard, biblioteca, editor modular, design system, modo simples e avançado | [SPEC-17](../../specs/SPEC-17-frontend-ux.md) |
| **Infra** | Hospedagem com sandbox, ambientes, CI/CD, domínios, segredos, backup | [SPEC-18](../../specs/SPEC-18-infrastructure.md) |
| **Prontidão para lançamento** | Licenças, LGPD, rate limiting, abuso, observabilidade, revisão de segurança | [SPEC-19](../../specs/SPEC-19-launch-readiness.md) |

## 4. Decisões propostas

| Decisão | Registro |
|---|---|
| Manter o **monólito modular** (uma imagem, dois processos: `api` e `worker`). O motor continua isolado | [ADR-009](../adr/ADR-009-product-modular-monolith.md) |
| **JWT de acesso curto + refresh opaco rotativo**, ambos em cookies `HttpOnly`. Email/senha e Google OIDC | [ADR-010](../adr/ADR-010-authentication-jwt-cookies.md) |
| **Fly.io** para API e worker, com VPS como plano B. Front estático em CDN. Neon e Cloudflare R2. Railway descartada | [ADR-011](../adr/ADR-011-hosting.md) |
| Uma nova API de produto **`/v2`** com modelo de usuário e projeto. A `/v1` é removida após a migração do front. Os contratos do motor (schema v1) não mudam | SPEC-14 |

O ADR-005 (workspace anônimo em memória) fica **substituído** para o produto hospedado. O CLI local e o modo de desenvolvimento continuam funcionando sem conta.

## 5. Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| Licença AGPL não resolvida | Lançamento bloqueado ou obrigação de abrir o código | Decisão na fase 0 (SPEC-19 LCH-01) |
| Provedor sem Landlock | Workers sem isolamento processando arquivos de terceiros | Spike na fase 0. O startup continua falhando sem sandbox (SPEC-18 INF-01) |
| Custo de CPU por job (PDF de 4 regiões ≈ 16 s, PNG A2 300 DPI ≈ 18 s) | Fila longa e custo alto | Cotas por plano, exports assíncronos com cache, escala de workers por profundidade da fila (SPEC-16) |
| Migração de dados da `/v1` | Perda de trabalho | Os dados atuais são efêmeros (TTL de 1 h). Não há nada a migrar, apenas desligar |
| Reescrita grande do front | Regressões de UX e acessibilidade | Refatoração incremental guiada pelos 19 cenários Playwright existentes (SPEC-17) |
