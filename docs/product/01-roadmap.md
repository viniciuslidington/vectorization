# Roadmap de produto: do protótipo ao lançamento

Data: 2026-12-11 · Status: proposta · Pré-requisito: [revisão de arquitetura](00-revisao-arquitetura.md)

O plano está organizado em **eixos** (o que melhora) e **fases** (em que ordem). Cada eixo tem uma ou mais specs com requisitos numerados. Cada fase termina num **gate** verificável. Pagamento está fora do escopo, mas a SPEC-15 define o ponto de extensão (*entitlements* e medição de uso) que a futura spec de cobrança vai usar.

Tamanhos são relativos (P ≈ até 1 semana, M ≈ 2 semanas, G ≈ 3 a 4 semanas para uma pessoa) e servem para ordenar o trabalho, não como prazo.

## Eixos e specs

| Eixo | Objetivo | Specs | Tamanho |
|---|---|---|---|
| A. Identidade | Contas com email/senha e Google; sessão JWT em cookies | [SPEC-13](../../specs/SPEC-13-identity.md) | G |
| B. Back-end | Módulos por domínio, configuração, migrações, persistência única | [SPEC-14](../../specs/SPEC-14-backend-architecture.md) | M |
| C. Biblioteca e armazenamento | Projetos, histórico, object storage, retenção, cotas | [SPEC-15](../../specs/SPEC-15-library-storage.md) | M |
| D. Processamento e entrega | Fila multiusuário, progresso, exports assíncronos com cache | [SPEC-16](../../specs/SPEC-16-processing-delivery.md) | M |
| E. UI/UX | App shell, autenticação, dashboard, editor modular, design system | [SPEC-17](../../specs/SPEC-17-frontend-ux.md) | G |
| F. Infra | Hospedagem com sandbox, ambientes, CI/CD, backup | [SPEC-18](../../specs/SPEC-18-infrastructure.md) | M |
| G. Lançamento | Licenças, LGPD, abuso, observabilidade, revisão de segurança | [SPEC-19](../../specs/SPEC-19-launch-readiness.md) | M |

## Dependências

```mermaid
flowchart TD
  F0[F0 Fundações<br/>settings · Alembic · pool · esqueleto de módulos · dev local]
  F1[F1 Identidade<br/>SPEC-13]
  F2[F2 Biblioteca + storage<br/>SPEC-15]
  F3[F3 Processamento multiusuário<br/>SPEC-16]
  F4a[F4a Design system + app shell<br/>SPEC-17 UX-01..04]
  F4b[F4b Editor + biblioteca no front<br/>SPEC-17 UX-05..10]
  F5[[Pendência: lançamento<br/>SPEC-18 · SPEC-19]]
  F0 --> F1 --> F2 --> F3 --> F5
  F0 --> F4a --> F4b
  F1 --> F4b
  F2 --> F4b
  F4b --> F5
```

O trabalho de design system e app shell (F4a) pode correr **em paralelo** com F1–F3, porque não depende das novas APIs.

## Fases

### F0: Fundações (M)

**Status:** Concluída em 2026-12-11 no commit `6eb60e3` ([docs/PROJECT_STATE.md#f0-handoff](../PROJECT_STATE.md#f0-handoff)).

Objetivo: preparar o esqueleto e o ambiente de desenvolvimento sem mudar o comportamento.

| Entrega | Requisito |
|---|---|
| Ambiente local com `docker compose` (Postgres 17 + MinIO como S3) para desenvolver e testar os adaptadores reais | INF-02 (só `dev`) |
| `Settings` central com `pydantic-settings` e perfis `dev`/`test`/`prod` | BE-02 |
| Alembic com uma migração inicial equivalente ao schema `vec_*` atual | BE-04 |
| Pool de conexões (`psycopg_pool`) e remoção do `CREATE TABLE` no startup | BE-05 |
| Esqueleto de pacotes (`identity`, `library`, `processing`, `delivery`, `storage`, `platform`) com regras de import verificadas no CI | BE-01, BE-03 |

**Gate F0:** suíte atual verde com Alembic e pool; teste de fronteiras no CI; `docker compose up` sobe o ambiente local; nenhum endpoint `/v1` alterado.

### F1: Identidade (G)

**Status:** Concluída em 2026-12-11 nos commits `c90803e` / `052d049` ([docs/PROJECT_STATE.md#f1--f4a-handoff](../PROJECT_STATE.md#f1--f4a-handoff)).

Objetivo: contas com email/senha, Google OIDC+PKCE, sessões em cookies e proteção CSRF/rate limit.

| Entrega | Requisito |
|---|---|
| Tabelas `users`, `oauth_accounts`, `auth_sessions`, `auth_tokens`, `auth_attempts` | AUTH-01 |
| Cadastro, login, logout, logout global, refresh com rotação e detecção de reuso | AUTH-02..06 |
| Verificação de email e recuperação de senha com provedor de email transacional | AUTH-07, AUTH-08 |
| Login com Google (OIDC + PKCE) e vínculo de contas | AUTH-09, AUTH-10 |
| CSRF, CORS, rate limiting e mensagens sem enumeração de contas | AUTH-11..13 |
| Páginas `/entrar`, `/cadastro`, `/recuperar-senha`, `/redefinir-senha`, `/verificar-email` e cliente HTTP com refresh automático | UX-03 |

**Gate F1:** testes de contrato e de segurança da SPEC-13 verdes; Playwright cobre cadastro → verificação → login → refresh → logout; a chave `VECTORIZATION_ACCESS_KEY` deixa de ser necessária com a flag `AUTH_MODE=accounts`.

### F2: Biblioteca e armazenamento (M)

**Status:** Concluída em 2026-12-11 no commit `376c8a5` ([docs/PROJECT_STATE.md#f2-handoff](../PROJECT_STATE.md#f2-handoff)).

| Entrega | Requisito |
|---|---|
| Porta `BlobStore` com adaptadores R2/S3, sistema de arquivos local e memória | LIB-01 |
| Projetos, documentos, seleções versionadas e assets com dono `user_id` | LIB-02..05 |
| API `/v2/projects`, `/v2/documents`, `/v2/assets` com paginação | LIB-06 |
| Retenção, exclusão em cascata e purga de blobs | LIB-07, LIB-08 |
| `Entitlements` (plano `free`) e medição de uso | LIB-09, LIB-10 |

**Gate F2:** um usuário envia um PDF, fecha o navegador, volta no dia seguinte e encontra o projeto e os logos aprovados; outro usuário recebe 404 em todos os recursos alheios; nenhum binário novo vai para o Postgres.

### F3: Processamento multiusuário (M)

**Status:** Concluída em 2026-12-11 no commit `2cc0c20` ([docs/PROJECT_STATE.md#f3-handoff](../PROJECT_STATE.md#f3-handoff)).

| Entrega | Requisito |
|---|---|
| Fila no Postgres com `FOR UPDATE SKIP LOCKED`, lease, heartbeat e recuperação | PROC-01..03 |
| Justiça entre usuários e limites por plano | PROC-04 |
| Cancelamento efetivo com término do subprocesso | PROC-05 |
| Progresso por polling com backoff e `ETag` | PROC-06 |
| Exports de impressão assíncronos, com deduplicação e cache por chave de conteúdo | DLV-01..04 |
| Métricas por estágio | PROC-08 |

**Gate F3:** teste de carga com 20 usuários simulados sem `429` global; matar o worker durante um job faz o job ser retomado por outro worker; p95 de um download repetido de A2 abaixo de 1 s (cache).

### F4: UI/UX (G, em duas partes)

**Status:** Concluída em 2026-12-11 — **F4a** nos commits `57ea1ca` / `01d0e70` ([docs/PROJECT_STATE.md#f1--f4a-handoff](../PROJECT_STATE.md#f1--f4a-handoff)) e **F4b** nos commits `ec21e62` / `84db951` / `bd51822` ([docs/PROJECT_STATE.md#f4b-handoff](../PROJECT_STATE.md#f4b-handoff)).

- **F4a**, em paralelo desde F0: tokens e componentes base, app shell, landing indexável e páginas de autenticação (UX-01..04).
- **F4b**, depois de F1 e F2: dashboard, biblioteca, editor decomposto em estado de domínio, modos simples e avançado, retomada de trabalho e exports assíncronos na UI (UX-05..10).

**Gate F4:** os 19 cenários Playwright atuais, adaptados, continuam verdes; novos cenários de biblioteca e autenticação passam; auditoria WCAG 2.1 AA sem violações críticas; Lighthouse da landing ≥ 90 em performance, acessibilidade e SEO.

### Pendência: lançamento (adiado)

Decisão de 2026-12-11: **construímos F0–F4 agora e deixamos o lançamento para o futuro.** Enquanto esta pendência estiver aberta, o produto roda apenas em ambiente local e de desenvolvimento, sem acesso público. O deploy atual na Vercel fica congelado no último commit compatível com a `/v1` ou é desligado, porque a F1 remove a chave de acesso e a F4b remove a `/v1`.

O que fica para depois, com o motivo de poder esperar:

| Item | Requisito | Por que pode esperar | Quando volta a ser obrigatório |
|---|---|---|---|
| Licença do PyMuPDF (Artifex ou AGPL) | LCH-01 | A AGPL só cria obrigação quando há usuários interagindo pela rede | Antes de **qualquer** acesso de terceiros, incluindo beta fechado |
| Spike de hospedagem e escolha do provedor | INF-01, ADR-011 | O código é independente do provedor; o sandbox continua sendo verificado no startup | Antes do primeiro deploy fora da máquina local |
| Ambientes `staging`/`prod`, pipeline de deploy, domínios e segredos | INF-02..05 | Construímos e testamos com `docker compose` e CI | Junto com o spike |
| Escala de workers, backup e custos | INF-06..08 | Dependem do provedor | Antes do beta |
| Termos, privacidade e aceite | LCH-02 | Não há usuários externos | Antes do beta |
| Observabilidade, SLOs, alertas e runbooks | LCH-05, LCH-08 | Logs estruturados e métricas de fila entram durante a construção (SPEC-14 `platform`, SPEC-16 PROC-08); SLOs, alertas e coleta dependem do provedor | Antes do beta |
| Revisão de segurança, DAST e pentest | LCH-06 | Os testes de segurança de SPEC-13/15/16 são escritos durante a construção | Antes do beta |
| Etapas beta → público | LCH-07 | | No lançamento |

**Continuam dentro da construção** (não são adiados, porque fazem parte da funcionalidade): rate limiting e anti-abuso básico (AUTH-13, LCH-04 sem CAPTCHA), exportação e exclusão de dados (LCH-03, AUTH-15), `Entitlements` e cotas (LIB-09) e o teste de carga local da SPEC-16.

## Fora de escopo deste plano

- **Pagamento e planos pagos.** A spec futura vai implementar a porta `Entitlements` (SPEC-15 LIB-09) e consumir os eventos de uso (LIB-10).
- Equipes, organizações e compartilhamento entre usuários.
- API pública para terceiros e chaves de API.
- Internacionalização além de pt-BR (os textos serão centralizados para permitir isso depois).
- Alterações no motor de vetorização ou nos limiares de qualidade.

## Como executar

Cada spec, quando aprovada, vira um **plano de implementação** com tarefas pequenas e testes (formato `docs/superpowers/plans/`). Os PRs referenciam os IDs de requisito, como já é a convenção em `specs/README.md`, e atualizam `docs/PROJECT_STATE.md` com evidência real.
