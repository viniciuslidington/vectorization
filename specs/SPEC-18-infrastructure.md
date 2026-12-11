# SPEC-18: Infraestrutura, ambientes e entrega contínua

Status: proposta · Eixo F · **Adiada** junto com o lançamento, exceto o ambiente `dev` local (INF-02) · Decisão: [ADR-011](../docs/adr/ADR-011-hosting.md)

## 1. Objetivo

Hospedar o produto num ambiente que **mantém o sandbox dos workers** (Landlock ABI ≥ 3 + seccomp), sem limite artificial de duração de request para trabalho pesado, com ambientes separados, deploy automatizado, migrações seguras e backups testados.

## 2. Topologia alvo

```mermaid
flowchart LR
  U[Navegador] -->|HTTPS| CDN[Front estático<br/>Cloudflare Pages ou Vercel<br/>vetoriza.app]
  U -->|HTTPS + cookies| API[api.vetoriza.app<br/>Fly.io · processo api<br/>2+ máquinas gru]
  API --> PG[(Neon Postgres<br/>sa-east-1)]
  W[Fly.io · processo worker<br/>N máquinas gru] --> PG
  API & W --> R2[(Cloudflare R2<br/>bucket privado)]
  U -->|URL assinada 60 s| R2
  API & W --> M[Email transacional]
  API & W --> O[Observabilidade<br/>logs · métricas · erros]
```

- **Uma imagem Docker**, com dois *process groups* no Fly (`api` e `worker`), a partir do `Dockerfile.api` atual (já não-root e com `libseccomp2`).
- **Região primária** em São Paulo (`gru` no Fly, `sa-east-1` no Neon), perto do público brasileiro e com Postgres e workers na mesma região.
- O front estático **sai do container** (o `Dockerfile` raiz deixa de copiar o `frontend/out` em prod) e vai para um CDN.

## 3. Requisitos

### INF-01: Spike de hospedagem (bloqueador do primeiro deploy)

1. `fly launch` com o `Dockerfile.api`, em uma máquina `shared-cpu-2x` com 2 GB.
2. Executar no host:
   - `check_worker_sandbox()`;
   - `cat /sys/kernel/security/lsm`, que deve conter `landlock`;
   - o probe de ABI do `_linux_worker`;
   - `pytest tests/security tests/ingestion/test_limits_and_policy.py`.
3. Processar os fixtures sintéticos de M08 (PDF de quatro logos e PNG transparente) e comparar os SHA-256 com o resultado local.
4. Registrar no ADR-011: versão do kernel, ABI do Landlock e tempos.

**Critério:** tudo verde → Fly. Falha no Landlock ou no seccomp → repetir na **VPS** (Hetzner CPX31 ou equivalente com Debian 12/13 e kernel ≥ 6.1), com Docker e Caddy ou Coolify. Cloud Run gen2 é a terceira opção. Em **nenhum** caso se desliga o sandbox para "fazer funcionar".

### INF-02: Ambientes

| Ambiente | Front | API e worker | Banco | Storage | Uso |
|---|---|---|---|---|---|
| `dev` | `next dev` | `uvicorn` local | Postgres local (Docker) ou branch do Neon | `FsBlobStore` | Desenvolvimento |
| `preview` | Deploy de preview por PR | Opcional: app Fly efêmero por PR, só quando a label `deploy-preview` estiver presente | Branch do Neon por PR (copy-on-write) | Bucket `-preview` com prefixo por PR | Revisão |
| `staging` | `staging.vetoriza.app` | App Fly `vetoriza-staging` | Banco Neon `staging` | Bucket `-staging` | Ensaio de release e teste de carga |
| `prod` | `vetoriza.app` | App Fly `vetoriza-prod` | Neon `prod` | Bucket `-prod` | Usuários |

- Segredos separados por ambiente. Credenciais OAuth do Google distintas por ambiente (os redirect URIs diferem).
- O preview do front sem API própria aponta para a API de staging, e a allowlist de CORS de staging aceita o padrão de URL de preview (SPEC-13 AUTH-12).

### INF-03: Domínios, TLS e cabeçalhos

- `vetoriza.app` (front) e `api.vetoriza.app` (API). O nome é ilustrativo, e a regra é que os dois sejam do **mesmo domínio registrável**.
- HSTS com `max-age=31536000; includeSubDomains` depois de validado. CSP do front atualizada com `connect-src https://api.vetoriza.app https://<bucket>.r2.cloudflarestorage.com` (upload direto) e `img-src 'self' blob: data: https://<bucket-endpoint>`. `frame-ancestors 'none'` mantido.
- O bucket do R2 tem uma regra de CORS que permite `PUT` e `GET` somente de `APP_ORIGINS`, com os cabeçalhos `Content-Type` e `Content-Length`, para o upload direto da SPEC-15 LIB-03.
- A API mantém `TrustedHostMiddleware`, aceitando apenas `api.<domínio>` e o host interno de health check do provedor.
- Proxy headers: com o Fly na frente, `--proxy-headers` é ligado **apenas** confiando nos IPs do proxy do Fly (`--forwarded-allow-ips`), para que o rate limit por IP use o IP real.

### INF-04: Pipeline de CI/CD (GitHub Actions)

```mermaid
flowchart LR
  PR[Pull request] --> CI[lint · mypy · pytest+PG · fronteiras · Playwright · audit]
  CI --> PV[preview front + branch Neon]
  M[merge em main] --> B[build imagem<br/>tag = SHA, SBOM, scan]
  B --> MS[alembic upgrade em staging]
  MS --> DS[deploy staging]
  DS --> SM[smoke e2e em staging]
  SM -->|aprovação manual| MP[alembic upgrade em prod]
  MP --> DP[deploy prod rolling]
  DP --> SP[smoke prod + watch 10 min]
```

- O job `foundation` atual continua e ganha `alembic upgrade head` num banco vazio, o teste de fronteiras (SPEC-14 BE-03) e a verificação de tipos gerados do OpenAPI.
- A imagem é publicada no registry do Fly (ou GHCR) com tag do commit. A **mesma imagem** vai de staging para prod.
- Segurança da cadeia: `uv lock --check` (já existe), `npm audit --omit=dev`, `pip-audit`, scan da imagem (Trivy) e Dependabot ou Renovate.
- As migrações rodam como `release_command` do Fly ou como um job separado **antes** do deploy. O deploy falha se a migração falhar.
- O rollback é feito com o redeploy da imagem anterior. As migrações seguem *expand/contract* (SPEC-14 BE-04), então a versão N-1 do código funciona com o schema N.

### INF-05: Configuração e segredos

- `fly secrets` (ou o gerenciador do provedor escolhido) para todos os segredos da SPEC-13 §5, `DATABASE_URL` (pooled e direta), as credenciais do R2 e a chave do email.
- Nenhum segredo vai para o front. As únicas variáveis públicas do front são `NEXT_PUBLIC_API_ORIGIN` e `NEXT_PUBLIC_ENV`.
- Rotação documentada: as chaves JWT têm rotação semestral via `kid` (SPEC-13 AUTH-04). As credenciais de storage e de banco são rotacionadas anualmente ou em incidente.

### INF-06: Capacidade e escala

- `api`: no mínimo 2 máquinas `shared-cpu-1x` com 1 GB, com autoscale por concorrência de conexões e health check em `/readyz`.
- `worker`: máquinas `performance-2x` com 4 GB (o pico de RSS medido no M09 sem modelos foi de cerca de 187 MiB por runner, mas o render de 600 DPI e o pipeline pedem folga). Um processo de worker por vCPU dedicada.
- Escala do worker por **profundidade da fila**: uma tarefa agendada lê `jobs_queued` e chama a API de máquinas do Fly para ligar e desligar workers entre `min=1` e `max=N`. O ponto de partida é N=4, ajustado pelo teste de carga da SPEC-16.
- Neon: o *autoscaling* de compute é ligado. O pooler (PgBouncer) é usado pela API, e o worker usa conexão direta para `LISTEN/NOTIFY` (que não funciona via pooler em modo transação).

### INF-07: Backup e recuperação

- Neon: *point-in-time restore* com a retenção do plano contratado (no mínimo 7 dias). **Teste de restauração** trimestral: restaurar numa branch, rodar os smoke tests e registrar o tempo.
- R2: versionamento de objetos **desligado** (a exclusão precisa ser efetiva para a LGPD). Os assets são reproduzíveis a partir do original enquanto ele existir, e a perda de bucket é tratada como incidente de disponibilidade, não de integridade. Essa decisão é revisitável se houver plano pago com garantia.
- Os objetivos iniciais são **RPO ≤ 24 h** para metadados (PITR dá muito menos) e **RTO ≤ 4 h**.

### INF-08: Custos (ordem de grandeza para planejar)

| Item | Estimativa mensal inicial | Observação |
|---|---|---|
| Fly: 2 × API pequena + 1–2 workers dedicados | US$ 40–120 | Cresce com o número de workers |
| Neon | US$ 0–70 | Free/Launch no beta, Scale no público |
| Cloudflare R2 | US$ 0–15 | Sem custo de saída de dados (egress) |
| Front (Cloudflare Pages ou Vercel Hobby/Pro) | US$ 0–20 | |
| Email transacional (Resend ou SES) | US$ 0–20 | |
| Observabilidade (plano free de Sentry + Grafana Cloud) | US$ 0–30 | |

São valores de referência para decisão e precisam ser confirmados nos preços vigentes na data da contratação.

## 4. Aceitação

- Spike do INF-01 registrado com evidências.
- `staging` e `prod` no ar com o pipeline completo. Um deploy de commit trivial vai de merge a staging sem intervenção manual.
- O smoke e2e em staging cobre: cadastro, login com Google (conta de teste), upload, processamento, download de SVG e export A2 assíncrono.
- O teste de restauração do backup foi executado uma vez antes do lançamento, com o tempo registrado.
- O teste de carga da SPEC-16 foi executado em staging.

## 5. Deixado para quem implementar

- Cloudflare Pages ou Vercel para o front. Ambos servem, e a escolha pode ser por preferência operacional.
- Resend ou Amazon SES para email.
- Sentry ou alternativa para erros, e Grafana Cloud, Axiom ou equivalente para logs e métricas (SPEC-19).
