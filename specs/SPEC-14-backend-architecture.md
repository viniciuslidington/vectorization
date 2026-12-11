# SPEC-14: Arquitetura do back-end de produto

Status: proposta · Eixo B · Fases F0–F3 · Decisão: [ADR-009](../docs/adr/ADR-009-product-modular-monolith.md)

## 1. Objetivo

Reorganizar `src/logo_vectorization/product/` num **monólito modular** com fronteiras explícitas por domínio, uma única implementação de persistência (Postgres + object storage), configuração validada e migrações versionadas. O motor de vetorização e seus contratos v1 **não mudam**.

## 2. Não-objetivos

- Reescrever o motor, os workers ou os gates de qualidade.
- Microsserviços, mensageria externa (Kafka/RabbitMQ) ou Redis como requisito. Redis pode entrar depois, atrás de uma porta.
- ORM completo. Mantemos SQL explícito com `psycopg` 3, como hoje.

## 3. Estrutura alvo

```
src/logo_vectorization/
├── core/ ingestion/ detection/ isolation/ extraction/   ← motor (inalterado)
├── tracing/ geometry/ evaluation/ pipeline/ exporters/   ← motor (inalterado)
└── product/
    ├── main.py              # create_app(settings) e entrypoints api/worker
    ├── settings.py          # Settings (pydantic-settings), perfis dev/test/prod
    ├── platform/            # infraestrutura compartilhada, sem regra de negócio
    │   ├── db.py            #   pool psycopg, transação, helpers de SQL
    │   ├── errors.py        #   AppError (antigo ApiError) + mapeamento HTTP
    │   ├── http.py          #   middlewares: origem, CORS, request-id, limites de corpo
    │   ├── observability.py #   logs JSON, métricas, tracing
    │   ├── ratelimit.py     #   porta RateLimiter + implementação Postgres
    │   ├── clock.py ids.py  #   relógio e UUIDv7 injetáveis
    │   └── outbox.py        #   eventos assíncronos (emails, purgas)
    ├── identity/            # SPEC-13
    │   ├── models.py service.py repository.py tokens.py passwords.py
    │   ├── google.py mailer.py
    │   └── routes.py        #   /v2/auth/*, /v2/me
    ├── library/             # SPEC-15: projetos, documentos, seleções, assets
    │   ├── models.py service.py repository.py inspection.py
    │   └── routes.py        #   /v2/projects, /v2/documents, /v2/assets
    ├── processing/          # SPEC-16: fila, worker, execução de regiões
    │   ├── models.py service.py queue.py runner.py worker.py
    │   └── routes.py        #   /v2/jobs
    ├── delivery/            # SPEC-16: exports, impressão, contorno, cache
    │   ├── service.py printing.py outline.py cache.py
    │   └── routes.py        #   /v2/exports
    ├── storage/             # porta BlobStore + adaptadores s3/fs/memory
    └── entitlements/        # SPEC-15: limites por plano e medição de uso
migrations/                  # Alembic (env.py + versions/)
```

O que acontece com os arquivos atuais:

| Atual | Destino |
|---|---|
| `api.py` (factories e CLI) | `main.py` |
| `auth.py`, `database/sessions.py`, `http/access.py` | Removidos em BE-08, substituídos por `identity/` |
| `state.py`, `jobs.py` (em memória) | Removidos. Os testes usam Postgres real (já existe no CI) ou fakes das portas |
| `database/workspaces.py` | `library/repository.py` (dono passa a ser `user_id`) |
| `database/jobs.py`, `job_model.py`, `selected.py`, `db_jobs.py`, `worker.py` | `processing/` |
| `printing.py`, `_print_worker.py`, `_outline.py`, `_strip_png.py`, `application/exports.py` | `delivery/` |
| `application/document_state.py`, `inspection.py`, `application/documents.py` | `library/` |
| `contracts.py` | Dividido em `*/models.py` por módulo. Os tipos do motor continuam vindo de `core` |
| `http/policy.py`, `http/payloads.py` | `platform/http.py`, `platform/errors.py` |
| `runtime.py` | `platform/` (sandbox check) e `settings.py` (config do motor) |

## 4. Requisitos

### BE-01: Fronteiras de módulo

- Cada módulo de domínio expõe **apenas** `service.py` (casos de uso) e `models.py` (tipos públicos) para os outros módulos. `repository.py` e `routes.py` são privados.
- Direção permitida das dependências:

```mermaid
flowchart LR
  routes --> service --> repository --> platform
  service --> storage
  service --> entitlements
  processing.service --> library.service
  delivery.service --> processing.service
  library.service & processing.runner --> motor[(motor: pipeline, ingestion, ...)]
  identity -.não depende de.-> library
```

- `identity` não importa nenhum outro módulo de domínio. Os outros módulos recebem apenas `UserId` e `User`.
- Só `library` (inspeção) e `processing` (execução) importam o motor.

### BE-02: Configuração

- `Settings(BaseSettings)` com subgrupos `db`, `auth`, `storage`, `mail`, `limits` e `observability`. Valida tudo no startup e falha com uma mensagem clara.
- `ENV ∈ {dev, test, preview, staging, prod}`. Em `prod`, o startup falha se `AUTH_MODE=local`, se o storage for `memory`, se algum segredo tiver menos de 32 bytes ou se `APP_ORIGINS` contiver `http://`.
- `create_app(settings)` e `create_worker(settings)` são as únicas factories. Os entrypoints leem o ambiente uma vez e repassam.

### BE-03: Regras de import verificadas

- Um teste em `tests/architecture/test_boundaries.py` (com `import-linter` ou um script `ast`) falha se:
  - um módulo importar `repository`/`routes` de outro;
  - `identity` importar `library`, `processing` ou `delivery`;
  - algo fora de `library` e `processing` importar o motor;
  - o motor importar `product`.
- Roda no CI junto com o `ruff` e o `mypy --strict`, que já existem.

### BE-04: Migrações

- **Alembic** com migrações em SQL explícito (`op.execute`). O SQLAlchemy entra só como dependência do Alembic.
- A migração `0001` recria o schema `vec_*` atual. Ela é necessária para que staging e prod migrem sem `CREATE IF NOT EXISTS`. As migrações seguintes criam as tabelas de SPEC-13, SPEC-15 e SPEC-16 e, por fim, removem as `vec_*` (BE-08).
- As migrações rodam como **etapa de release** (SPEC-18 INF-04), nunca no startup da API. A API verifica no startup se a revisão do banco é a esperada e falha se não for.
- Cada migração precisa ser compatível com a versão anterior do código durante o deploy (padrão *expand → migrate → contract*).

### BE-05: Acesso a dados

- `psycopg_pool.ConnectionPool` (sync) com tamanho configurável, por padrão `min=2`, `max=10` por processo. Cada repositório recebe uma conexão ou transação do serviço, e não abre conexões próprias.
- Transações explícitas nos casos de uso (`with db.transaction() as tx:`).
- Para o Neon, use a URL **pooled** na API e a URL **direta** nas migrações e nos locks de longa duração da fila.
- Os advisory locks globais de admissão (`pg_advisory_xact_lock(438190, 1)`) são removidos. Cotas por usuário usam `SELECT ... FOR UPDATE` na linha do usuário ou contadores atômicos (SPEC-15 LIB-09).

### BE-06: Erros

- Os `AppError(status, code, message, issue?)` atuais continuam, com o mesmo envelope `{"error": {"code", "message", "issue"}}`.
- Novos códigos são documentados em `platform/errors.py`, numa tabela única que gera a seção de erros do OpenAPI: `AUTH_REQUIRED`, `TOKEN_EXPIRED`, `SESSION_REVOKED`, `INVALID_CREDENTIALS`, `EMAIL_TAKEN`, `EMAIL_NOT_VERIFIED`, `QUOTA_EXCEEDED`, `RATE_LIMITED`, `CSRF_REJECTED`.
- Exceções não tratadas viram `500 INTERNAL_ERROR` com `request_id` no corpo, e o stack vai apenas para o log e o rastreador de erros.

### BE-07: API `/v2`

- Todas as rotas novas ficam em `/v2`. Os recursos são **do usuário**, sem workspace.
- Usa paginação por cursor (`?cursor=&limit=` → `{items, next_cursor}`).
- Rotas que criam jobs ou exports aceitam o cabeçalho `Idempotency-Key`, mantendo a semântica atual.
- O OpenAPI é publicado em `/v2/openapi.json`, e os tipos TypeScript do front são **gerados** dele (SPEC-17 UX-02). Um teste do CI falha se o schema mudar sem regenerar os tipos.
- Health checks: `GET /healthz` (processo vivo) e `GET /readyz` (banco acessível, migração correta e storage acessível).

### BE-08: Remoção da `/v1` de produto

Depois que o front usar só `/v2` (gate F4b), saem `/v1/auth/*`, `/v1/workspaces`, `/v1/documents`, `/v1/uploads`, `/v1/jobs`, `HostedSessions`, `Registry` e `Jobs` em memória, além das tabelas `vec_*`. O CLI `logo-vectorize` não é afetado, e os contratos do motor (`schemas/v1/contracts.json`) continuam. O `docs/product-api.md` é reescrito para a `/v2`.

### BE-09: Testes

- A pirâmide: unitários de serviço com portas fake (`MemoryBlobStore`, `FakeMailer`, `FrozenClock`); repositórios contra Postgres real (fixture com banco temporário por sessão de teste e `TRUNCATE` por teste); API com `httpx.ASGITransport`; e2e com Playwright.
- Os 280 testes atuais do motor e os de produto que ainda fizerem sentido são portados para a `/v2`. Os cenários de isolamento entre workspaces viram cenários de isolamento entre usuários.
- O `pytest` sem Postgres disponível pula apenas os testes marcados com `@pytest.mark.db`. O CI sempre os executa.

## 5. Aceitação

- Estrutura da seção 3 criada. `test_boundaries.py` verde.
- `alembic upgrade head` num banco vazio produz o schema esperado. `alembic downgrade -1` funciona para a última migração.
- `ruff`, `mypy --strict`, a suíte completa e o Playwright verdes.
- Nenhum `environ[...]` fora de `settings.py`. Nenhum `CREATE TABLE` fora de `migrations/`.

## 6. Deixado para quem implementar

- Escolher entre `import-linter` e o teste caseiro com `ast`.
- A ordem exata de mover arquivos. A recomendação é por módulo, um PR por módulo, mantendo a suíte verde a cada passo.
