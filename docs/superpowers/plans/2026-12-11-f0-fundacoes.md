# F0: Fundações do back-end de produto: plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Preparar a base do back-end de produto (ambiente local com Postgres e MinIO, configuração validada, pool de conexões, migrações Alembic e esqueleto de módulos com fronteiras verificadas) sem alterar nenhum endpoint `/v1`.

**Architecture:** Mudanças contidas em `src/logo_vectorization/product/`. `Database` passa a usar `psycopg_pool` e deixa de criar tabelas no startup. O schema vira a migração Alembic `0001`, empacotada no wheel. Um `ProductSettings` (pydantic-settings) substitui as leituras de `os.environ` nas factories. Os novos pacotes de domínio nascem vazios, e um teste AST impõe as regras de import da SPEC-14.

**Tech Stack:** Python 3.12, FastAPI, psycopg 3 + psycopg_pool, Alembic (SQLAlchemy só como dependência dele), pydantic-settings, pytest, Docker Compose (Postgres 17, MinIO).

**Spec:** [SPEC-14](../../../specs/SPEC-14-backend-architecture.md) (BE-01..05), [roadmap F0](../../product/01-roadmap.md#f0-fundações-m), [SPEC-18 INF-02 (só dev)](../../../specs/SPEC-18-infrastructure.md)

## Global Constraints

- Nenhuma rota, payload ou código de erro de `/v1` muda. `tests/product/*` continua verde sem edição de asserts.
- Os nomes de variáveis de ambiente existentes são mantidos: `DATABASE_URL`, `VECTORIZATION_PUBLIC_ORIGIN`, `VECTORIZATION_ACCESS_KEY`, `VERCEL_URL`.
- Nenhum `environ[...]`/`environ.get` sob `src/logo_vectorization/product/` fora de `settings.py`.
- Nenhum `CREATE TABLE` fora de `src/logo_vectorization/product/migrations/`.
- Dependências novas só no extra `product` de `pyproject.toml`, com faixas no mesmo estilo das existentes, e `uv.lock` atualizado (`uv lock`).
- Python `>=3.12,<3.13`; `ruff check`, `ruff format --check` e `mypy --strict src` verdes.
- Credenciais do compose são **apenas de desenvolvimento** e nunca reutilizadas em outro ambiente.
- Após cada execução de testes, apague as saídas geradas (`AGENTS.md`). Use bancos e diretórios temporários.

## Review Focus

1. **Banco que já tem as tabelas `vec_*`** (Neon dev/preview criados pelo `initialize()` antigo): `upgrade` deve concluir sem erro e registrar a revisão `0001`. Teste na Task 3.
2. **Duas réplicas rodando `upgrade` ao mesmo tempo**: ambas terminam sem erro e a revisão fica `head`. O `env.py` serializa com advisory lock. Teste na Task 3.
3. **API iniciando contra um banco não migrado**: o startup falha com mensagem que manda rodar `logo-vectorize-migrate`, em vez de um erro SQL genérico na primeira request. Teste na Task 3.
4. **URL no formato `postgres://`** (Neon e Heroku usam esse esquema): o Alembic recebe `postgresql+psycopg://` e o psycopg recebe a URL original. Teste na Task 3.
5. **Conexão do pool derrubada pelo servidor** (reinício do Postgres, idle timeout do Neon): a request seguinte funciona porque o pool verifica a conexão antes de entregá-la. Teste na Task 2.

---

## File Structure

| Arquivo | Responsabilidade |
|---|---|
| `compose.yaml` | Postgres 17 + MinIO + criação do bucket de dev |
| `.env.example` | Variáveis de dev apontando para o compose |
| `src/logo_vectorization/product/settings.py` | `ProductSettings`: única leitura de ambiente do produto |
| `src/logo_vectorization/product/database/connection.py` | `Database` com pool, `require_schema()` e `close()` |
| `src/logo_vectorization/product/migrations/__init__.py` | `upgrade(url)`, `head_revision()`, `main()` (CLI) |
| `src/logo_vectorization/product/migrations/env.py` | Ambiente Alembic com advisory lock |
| `src/logo_vectorization/product/migrations/script.py.mako` | Template padrão do Alembic |
| `src/logo_vectorization/product/migrations/versions/0001_initial_schema.py` | Schema `vec_*` atual |
| `src/logo_vectorization/product/{platform,identity,library,processing,delivery,storage,entitlements}/__init__.py` | Pacotes vazios com docstring de responsabilidade |
| `tests/architecture/test_boundaries.py` | Regras de import da SPEC-14 BE-01/BE-03 |
| `tests/product/conftest.py` | Fixture `migrated_database` compartilhada |
| `tests/product/test_settings.py`, `test_database.py`, `test_migrations.py` | Testes das Tasks 1–3 |

---

### Task 1: Ambiente local (compose) e `ProductSettings`

**Files:**
- Create: `compose.yaml`, `.env.example`, `src/logo_vectorization/product/settings.py`, `tests/product/test_settings.py`
- Modify: `.gitignore` (adicionar `!.env.example` depois de `.env*`), `pyproject.toml` (extra `product`: `pydantic-settings>=2.6,<3`), `src/logo_vectorization/product/api.py:172-205`, `src/logo_vectorization/product/worker.py`, `README.md` (seção "Run the local editor")

**Interfaces:**
- Produces:
  - `class ProductSettings(BaseSettings)` com `env: Literal["dev","test","preview","staging","prod"] = "dev"` (alias `ENV`), `database_url: str | None` (alias `DATABASE_URL`), `public_origin: str | None` (alias `VECTORIZATION_PUBLIC_ORIGIN`), `access_key: str | None` (alias `VECTORIZATION_ACCESS_KEY`), `vercel_url: str | None` (alias `VERCEL_URL`), `db_pool_min: int = 1` (alias `DB_POOL_MIN`, ≥ 1), `db_pool_max: int = 10` (alias `DB_POOL_MAX`, ≥ `db_pool_min`). `model_config`: `env_file=None`, `extra="ignore"`, `populate_by_name=True`.
  - Propriedade `ProductSettings.hosted_origin -> str | None`: `public_origin` ou, se ausente e houver `vercel_url`, `f"https://{vercel_url}"`.
  - `def load_settings() -> ProductSettings` (sem cache, para os testes poderem usar `monkeypatch.setenv`).
- Desvio consciente da BE-02 na F0: os subgrupos `auth`, `storage` e `mail`, as validações de `ENV=prod` e as factories únicas `create_app(settings)`/`create_worker(settings)` entram junto com os campos que validam (F1 e F2). A F0 só centraliza a leitura do ambiente que já existe.

- [ ] **Step 1: Criar `compose.yaml`**

Serviços: `postgres` (`postgres:17-alpine`, `POSTGRES_USER=vectorization`, `POSTGRES_PASSWORD=dev-only`, `POSTGRES_DB=vectorization`, porta `127.0.0.1:5432:5432`, healthcheck `pg_isready -U vectorization`, volume nomeado `pgdata`); `minio` (`minio/minio`, `server /data --console-address :9001`, `MINIO_ROOT_USER=vectorization`, `MINIO_ROOT_PASSWORD=dev-only-secret`, portas `127.0.0.1:9000:9000` e `127.0.0.1:9001:9001`, volume `miniodata`, healthcheck `mc ready local`); `minio-init` (`minio/mc`, `depends_on: minio: condition: service_healthy`, comando `mc alias set local http://minio:9000 vectorization dev-only-secret && mc mb --ignore-existing local/vectorization-dev`, `restart: "no"`). Fixe as imagens por tag de versão, não `latest`.

- [ ] **Step 2: Verificar o compose**

Run: `docker compose config --quiet && docker compose up -d --wait postgres minio && docker compose run --rm minio-init && docker compose exec postgres pg_isready -U vectorization`
Expected: `accepting connections` e `Bucket created successfully` (ou "already exists" numa segunda execução). Depois: `docker compose down` (os volumes ficam).

- [ ] **Step 3: Criar `.env.example`** com `ENV=dev`, `DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization` e um comentário dizendo que as variáveis de storage entram na F2. Liberar no `.gitignore` com `!.env.example`.

- [ ] **Step 4: Escrever os testes que falham** em `tests/product/test_settings.py`

```python
def test_reads_existing_variable_names(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    monkeypatch.setenv("VECTORIZATION_PUBLIC_ORIGIN", "https://editor.example.test")
    s = load_settings()
    assert s.database_url == "postgresql://u:p@h/db"
    assert s.hosted_origin == "https://editor.example.test"
    assert (s.env, s.db_pool_min, s.db_pool_max) == ("dev", 1, 10)

def test_vercel_url_is_fallback_origin(monkeypatch):
    monkeypatch.delenv("VECTORIZATION_PUBLIC_ORIGIN", raising=False)
    monkeypatch.setenv("VERCEL_URL", "preview-abc.vercel.app")
    assert load_settings().hosted_origin == "https://preview-abc.vercel.app"

def test_rejects_unknown_env_and_inverted_pool(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    with pytest.raises(ValidationError): load_settings()
    monkeypatch.setenv("ENV", "dev"); monkeypatch.setenv("DB_POOL_MIN", "5"); monkeypatch.setenv("DB_POOL_MAX", "2")
    with pytest.raises(ValidationError): load_settings()

def test_no_environment_reads_outside_settings():
    # Percorre src/logo_vectorization/product/**/*.py exceto settings.py
    # e afirma que nenhum arquivo contém "environ" nem "getenv".
```

- [ ] **Step 5: Rodar e ver falhar**

Run: `uv run --locked --all-extras pytest tests/product/test_settings.py -v`
Expected: FAIL com `ModuleNotFoundError: logo_vectorization.product.settings` (rode `uv lock` antes, depois de adicionar a dependência).

- [ ] **Step 6: Implementar `settings.py` e migrar as factories**

`create_development_app`, `create_vercel_app`, `create_hosted_app` e `worker.main` chamam `load_settings()` e usam os campos. As mensagens de `ValueError` atuais permanecem idênticas, porque os testes de produto as verificam. `create_vercel_app` usa `settings.hosted_origin`.

- [ ] **Step 7: Rodar os testes**

Run: `uv run --locked --all-extras pytest tests/product -v`
Expected: PASS (os testes com Postgres podem pular sem `VECTORIZATION_TEST_DATABASE_URL`).

- [ ] **Step 8: Documentar no README** a sequência `docker compose up -d --wait` → `cp .env.example .env.local` → `npm --prefix frontend run dev:neon` (a Task 3 faz esse comando migrar antes de subir a API).

- [ ] **Step 9: Commit**

```bash
git add compose.yaml .env.example .gitignore pyproject.toml uv.lock README.md src/logo_vectorization/product/settings.py src/logo_vectorization/product/api.py src/logo_vectorization/product/worker.py tests/product/test_settings.py
git commit -m "feat: add local compose stack and validated product settings"
```

---

### Task 2: Pool de conexões em `Database`

**Files:**
- Modify: `src/logo_vectorization/product/database/connection.py`, `src/logo_vectorization/product/api.py` (lifespan fecha o pool), `src/logo_vectorization/product/worker.py`, `pyproject.toml` (extra `product`: `psycopg-pool>=3.2,<4`)
- Create: `tests/product/conftest.py`, `tests/product/test_database.py`

**Interfaces:**
- Consumes: `ProductSettings.db_pool_min/db_pool_max` (Task 1).
- Produces:
  - `Database(url: str, *, min_size: int = 1, max_size: int = 10)`.
  - `Database.connect() -> AbstractContextManager[psycopg.Connection]`, com a mesma semântica de hoje (commit ao sair sem exceção, rollback com exceção). Os chamadores existentes (`with self.database.connect() as db:`) não mudam.
  - `Database.close() -> None` (idempotente).
  - Fixture `test_database_url` em `tests/product/conftest.py`: lê `VECTORIZATION_TEST_DATABASE_URL` e faz `pytest.skip` se ausente.

- [ ] **Step 1: Escrever os testes que falham** (`tests/product/test_database.py`, todos usando `test_database_url`)

```python
def test_connections_are_reused(test_database_url):
    db = Database(test_database_url, min_size=1, max_size=1)
    try:
        with db.connect() as c: first = c.info.backend_pid
        with db.connect() as c: assert c.info.backend_pid == first
    finally:
        db.close()

def test_exception_rolls_back(test_database_url):
    # num connect() próprio (commitado), cria a tabela t_<uuid hex>;
    # num segundo connect(), insere uma linha e lança RuntimeError;
    # num terceiro, count(*) == 0; no finally, DROP TABLE.

def test_recovers_after_server_terminates_connection(test_database_url):
    db = Database(test_database_url, min_size=1, max_size=1)
    try:
        with db.connect() as c: pid = c.info.backend_pid
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute("SELECT pg_terminate_backend(%s)", (pid,))
        with db.connect() as c:
            assert c.execute("SELECT 1").fetchone() == (1,)
    finally:
        db.close()

def test_close_is_idempotent(test_database_url):
    db = Database(test_database_url); db.close(); db.close()
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `VECTORIZATION_TEST_DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization uv run --locked --all-extras pytest tests/product/test_database.py -v`
Expected: FAIL (`Database` não aceita `min_size`; o teste de reuso falha porque cada `connect()` abre um backend novo).

- [ ] **Step 3: Implementar**

`ConnectionPool(url, min_size=..., max_size=..., kwargs={"connect_timeout": 10, "prepare_threshold": None}, check=ConnectionPool.check_connection, open=True, name="vectorization")`. `connect()` retorna `self._pool.connection()`. O `prepare_threshold=None` atual é mantido por compatibilidade com o pooler do Neon. As factories passam `settings.db_pool_min/max`. O lifespan da API e o `finally` do worker chamam `database.close()`.

- [ ] **Step 4: Rodar a suíte de produto com Postgres**

Run: o mesmo prefixo de ambiente da Step 2 com `uv run --locked --all-extras pytest tests/product -v`
Expected: PASS, incluindo `test_vercel_api.py`.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock src/logo_vectorization/product/database/connection.py src/logo_vectorization/product/api.py src/logo_vectorization/product/worker.py tests/product/conftest.py tests/product/test_database.py
git commit -m "feat: pool PostgreSQL connections for the product API and worker"
```

---

### Task 3: Migrações Alembic e verificação de schema no startup

**Files:**
- Create: `src/logo_vectorization/product/migrations/__init__.py`, `env.py`, `script.py.mako`, `versions/__init__.py` (vazio), `versions/0001_initial_schema.py`, `tests/product/test_migrations.py`
- Modify: `src/logo_vectorization/product/database/connection.py` (remover `_SCHEMA` e `initialize`; adicionar `require_schema`), `src/logo_vectorization/product/api.py` (lifespan), `src/logo_vectorization/product/worker.py`, `tests/product/test_vercel_api.py:132-133`, `tests/product/conftest.py` (fixture `migrated_database`), `pyproject.toml` (extra `product`: `alembic>=1.14,<2`; script `logo-vectorize-migrate = "logo_vectorization.product.migrations:main"`), `scripts/dev.mjs` (com `--neon`, rodar a migração antes do uvicorn), `.github/workflows/ci.yml` (job `foundation`: `uv run --locked --all-extras logo-vectorize-migrate` com `DATABASE_URL=$VECTORIZATION_TEST_DATABASE_URL` antes do `pytest`), `specs/SPEC-14-backend-architecture.md` (o caminho das migrações passa a ser `src/logo_vectorization/product/migrations/`, para ir dentro do wheel e da imagem)

**Interfaces:**
- Consumes: `Database` (Task 2), `load_settings()` (Task 1).
- Produces:
  - `def alembic_url(url: str) -> str`: troca o esquema `postgres://` ou `postgresql://` por `postgresql+psycopg://`, sem alterar o resto.
  - `def upgrade(url: str, revision: str = "head") -> None` e `def head_revision() -> str`, via API programática do Alembic (`Config()` com `script_location` apontando para o diretório do pacote, sem `alembic.ini`).
  - `def main(argv: list[str] | None = None) -> int`: CLI `logo-vectorize-migrate [--revision REV]` que lê `DATABASE_URL` via `load_settings()` e sai com código 2 e mensagem clara se ela estiver ausente.
  - `Database.require_schema() -> None`: lê `SELECT version_num FROM alembic_version`. Se a tabela não existir ou a versão for diferente de `head_revision()`, levanta `RuntimeError("Database schema is not at revision <head>. Run logo-vectorize-migrate.")`.
  - Fixture `migrated_database(test_database_url) -> str` em `conftest.py`: roda `upgrade` uma vez por sessão e devolve a URL.
  - Fixture local `fresh_db(test_database_url) -> Iterator[str]` em `test_migrations.py`: cria `vec_mig_<uuid hex>` com uma conexão `autocommit`, devolve a URL desse banco e, no teardown, faz `DROP DATABASE ... WITH (FORCE)`.

- [ ] **Step 1: Escrever os testes que falham** (`tests/product/test_migrations.py`). Os testes que tocam o banco usam a fixture `fresh_db`.

```python
def test_alembic_url_accepts_both_schemes():
    assert alembic_url("postgres://u:p@h:5432/db?sslmode=require") == "postgresql+psycopg://u:p@h:5432/db?sslmode=require"
    assert alembic_url("postgresql://u@h/db") == "postgresql+psycopg://u@h/db"

def test_upgrade_creates_current_tables(fresh_db):
    upgrade(fresh_db)
    # information_schema.tables contém exatamente as 8 tabelas vec_* + alembic_version
    # e alembic_version.version_num == head_revision() == "0001"

def test_upgrade_adopts_database_created_by_legacy_initialize(fresh_db):
    # executa o SQL legado (copiado como constante LEGACY_SCHEMA no próprio teste)
    # e depois upgrade(fresh_db) termina sem erro com a revisão "0001"

def test_concurrent_upgrades_both_succeed(fresh_db):
    # duas threads chamam upgrade(fresh_db) ao mesmo tempo; nenhuma exceção; revisão "0001"

def test_require_schema_rejects_unmigrated_database(fresh_db):
    db = Database(fresh_db)
    try:
        with pytest.raises(RuntimeError, match="Run logo-vectorize-migrate"):
            db.require_schema()
    finally:
        db.close()

def test_downgrade_removes_tables(fresh_db):
    upgrade(fresh_db); upgrade(fresh_db, "base")
    # nenhuma tabela vec_* resta

def test_cli_without_database_url_exits_2(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main([]) == 2
    assert "DATABASE_URL" in capsys.readouterr().err
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `VECTORIZATION_TEST_DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization uv run --locked --all-extras pytest tests/product/test_migrations.py -v`
Expected: FAIL com `ModuleNotFoundError: logo_vectorization.product.migrations`.

- [ ] **Step 3: Implementar as migrações**

- `0001_initial_schema.py` (`revision = "0001"`, `down_revision = None`): `upgrade()` executa, via `op.execute`, o SQL atual de `_SCHEMA` **sem alterações**, mantendo o `IF NOT EXISTS` para adotar bancos legados. `downgrade()` remove as oito tabelas em ordem reversa de dependência.
- `env.py`: modo online apenas. Antes de `context.run_migrations()`, executa `SELECT pg_advisory_lock(438190, 9)` na conexão da migração e libera ao final. Esse lock serializa réplicas concorrentes; a segunda encontra a revisão já em `head` e não faz nada.

- [ ] **Step 4: Trocar `initialize()` por `require_schema()`** no lifespan da API (em `run_in_threadpool`) e no `worker.main`. Em `test_vercel_api.py`, substituir `database.initialize()` pela fixture `migrated_database` (com o teste recebendo a fixture). Em `dev.mjs`, com `--neon` e sem `--frontend-only`, executar `uv run --locked --all-extras logo-vectorize-migrate` com `apiEnv` e abortar se o código de saída for diferente de 0.

- [ ] **Step 5: Rodar a suíte completa com Postgres**

Run: `VECTORIZATION_TEST_DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization uv run --locked --all-extras pytest -q`
Expected: PASS. Depois, `grep -rn "CREATE TABLE" src/ | grep -v product/migrations` não retorna nada.

- [ ] **Step 6: Verificar o fluxo de dev**

Run: `docker compose up -d --wait postgres && cp .env.example .env.local && npm --prefix frontend run dev:neon`
Expected: o log mostra a migração para `0001` antes do uvicorn, e `http://127.0.0.1:3000/mesa` abre e aceita um upload do fixture sintético. Pare com Ctrl+C. Na segunda execução, a migração não faz nada.

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml uv.lock src/logo_vectorization/product/migrations src/logo_vectorization/product/database/connection.py src/logo_vectorization/product/api.py src/logo_vectorization/product/worker.py tests/product scripts/dev.mjs .github/workflows/ci.yml specs/SPEC-14-backend-architecture.md
git commit -m "feat: manage the product schema with Alembic migrations"
```

---

### Task 4: Esqueleto de módulos e teste de fronteiras

**Files:**
- Create: `src/logo_vectorization/product/{platform,identity,library,processing,delivery,storage,entitlements}/__init__.py` (uma docstring de uma linha com a responsabilidade copiada da tabela da SPEC-14 §3), `tests/architecture/__init__.py`, `tests/architecture/test_boundaries.py`

**Interfaces:**
- Produces: as constantes do teste, que as fases seguintes editam ao mover código:
  - `ENGINE = {"core","ingestion","detection","isolation","extraction","tracing","geometry","evaluation","pipeline","exporters"}`
  - `DOMAIN = {"identity","library","processing","delivery","storage","entitlements"}`
  - `PUBLIC_SUBMODULES = {"service","models"}`
  - `ENGINE_CONSUMERS = {"library","processing"}`
  - `LEGACY_ENGINE_IMPORTERS`: o conjunto **exato** de módulos de `product` que importam o motor hoje (levantado no Step 1), que deve encolher até ficar vazio na BE-08.

- [ ] **Step 1: Levantar o estado atual**

Run: `grep -rln "from \.\.\(core\|ingestion\|detection\|isolation\|extraction\|tracing\|geometry\|evaluation\|pipeline\|exporters\)\|from \.\.\.\(core\|ingestion\|pipeline\)\|logo_vectorization\.\(core\|pipeline\|ingestion\)" src/logo_vectorization/product`
Expected: uma lista de arquivos. Cada um, em forma de módulo (`logo_vectorization.product.api`, ...), entra em `LEGACY_ENGINE_IMPORTERS`.

- [ ] **Step 2: Escrever o teste**, com um resolvedor AST de imports. Para cada `.py`, calcule o nome do módulo e resolva `ImportFrom` relativos pelo `level` (incluindo `from . import x`, que gera `pacote.x`) e `Import` absolutos. Considere só alvos dentro de `logo_vectorization`. Regras:

```python
def test_engine_never_imports_product(): ...
    # nenhum módulo sob ENGINE importa logo_vectorization.product.*

def test_domain_modules_use_only_public_submodules(): ...
    # módulo em product.<A>.* importando product.<B>.<sub> (A != B, ambos em DOMAIN)
    # exige sub em PUBLIC_SUBMODULES ou importar o pacote product.<B> em si

def test_identity_is_independent(): ...
    # product.identity.* não importa product.{library,processing,delivery}

def test_platform_has_no_domain_dependency(): ...
    # product.platform.* não importa nenhum product.<DOMAIN>

def test_engine_used_only_by_consumers_and_legacy(): ...
    # importadores do motor dentro de product precisam estar em
    # product.{ENGINE_CONSUMERS}.* ou em LEGACY_ENGINE_IMPORTERS

def test_legacy_allowlist_is_exact(): ...
    # cada entrada de LEGACY_ENGINE_IMPORTERS existe e de fato importa o motor
    # (a lista não pode ter sobras: quem mover código precisa tirar a entrada)

def test_resolver_handles_relative_forms(tmp_path): ...
    # cria um pacote falso em tmp_path com "from ..core import x",
    # "from . import y" e "import logo_vectorization.pipeline as p"
    # e confere os alvos resolvidos
```

- [ ] **Step 3: Rodar**

Run: `uv run --locked --all-extras pytest tests/architecture -v`
Expected: antes de criar os pacotes, FAIL em `test_resolver_handles_relative_forms` (o resolvedor ainda não existe) e no import dos pacotes de domínio. Depois de criar os `__init__.py`, PASS.

- [ ] **Step 4: Prova negativa**

Adicione temporariamente `from ..library import repository` em `product/identity/__init__.py` e rode a Step 3: deve falhar em `test_identity_is_independent` **e** em `test_domain_modules_use_only_public_submodules`. Reverta a linha.

- [ ] **Step 5: Verificações de qualidade**

Run: `uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked --all-extras mypy src`
Expected: sem erros.

- [ ] **Step 6: Commit**

```bash
git add src/logo_vectorization/product/platform src/logo_vectorization/product/identity src/logo_vectorization/product/library src/logo_vectorization/product/processing src/logo_vectorization/product/delivery src/logo_vectorization/product/storage src/logo_vectorization/product/entitlements tests/architecture
git commit -m "test: enforce product module boundaries"
```

---

### Task 5: Gate F0 e registro

**Files:**
- Modify: `docs/PROJECT_STATE.md` (nova seção "F0 handoff" no formato do template do arquivo), `docs/product/01-roadmap.md` (F0 marcada como concluída, com link para o commit)

- [ ] **Step 1: Rodar o gate completo**

Run: `docker compose up -d --wait postgres && VECTORIZATION_TEST_DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization uv run --locked --all-extras pytest -q && npm --prefix frontend run build && npm --prefix frontend test`
Expected: Python e Playwright todos verdes. Registre as contagens reais, sem estimar.

- [ ] **Step 2: Limpeza (AGENTS.md)**

Run: `rm -rf frontend/test-results frontend/playwright-report frontend/out .pytest_cache && docker compose down`
Expected: `git status --short` mostra só os arquivos de documentação desta task.

- [ ] **Step 3: Registrar** em `PROJECT_STATE.md`: data, commits das Tasks 1–4, testes com resultados reais, ausência de mudança na `/v1` e próxima fase (F1, mais F4a em paralelo).

- [ ] **Step 4: Commit**

```bash
git add docs/PROJECT_STATE.md docs/product/01-roadmap.md
git commit -m "docs: record F0 foundations handoff"
```
