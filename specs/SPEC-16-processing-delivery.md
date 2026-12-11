# SPEC-16: Processamento multiusuário e entrega de exports

Status: proposta · Eixo D · Fase F3 · Depende de SPEC-14 e SPEC-15 · Base: [backend-remodeling](../docs/backend-remodeling.md)

## 1. Objetivo

Transformar a fila atual (um job por vez, limites globais, `advance()` por polling e render de impressão síncrono) numa fila **durável e justa entre usuários**, que se recupera de falhas de worker, cancela de verdade e entrega exports pesados de forma assíncrona e com cache. A semântica do pipeline (gates de qualidade, sandbox, idempotência e snapshot de seleção) é preservada.

## 2. Não-objetivos

- Paralelizar regiões de um mesmo job dentro de um processo (decisão posterior, a ser tomada com medição).
- GPU, modelos M09 ou mudança de limiares.
- Push por WebSocket. SSE fica como evolução opcional (PROC-06).

## 3. Modelo de execução

```mermaid
sequenceDiagram
  participant UI
  participant API
  participant PG as Postgres (jobs)
  participant W as Worker N
  participant S as BlobStore
  UI->>API: POST /v2/jobs {document_id, revision} + Idempotency-Key
  API->>API: entitlements.check(PROCESS, regiões)
  API->>PG: INSERT job (queued)
  API-->>UI: 202 {job}
  loop a cada ~1 s
    W->>PG: claim: SELECT … FOR UPDATE SKIP LOCKED (fair)
  end
  W->>PG: status=running, lease_until=now()+60s
  W->>S: carrega original/inventário do documento
  loop cada região habilitada
    W->>W: run_region (sandbox, deadline)
    W->>PG: grava job_region + asset + usage_event (1 transação)
    W->>PG: heartbeat (lease_until += 60s) e checa cancel_requested
  end
  W->>PG: status final
  UI->>API: GET /v2/jobs/{id} (If-None-Match)
  API-->>UI: 200 ou 304
```

## 4. Requisitos

### PROC-01: Tabela e estados

`jobs(id uuid pk, owner_id, document_id, kind text ('process'|'inspect'|'export'), selection_revision, selection jsonb, status, idempotency_key, total, finished, attempt int default 0, max_attempts int default 2, priority int default 0, cancel_requested_at, lease_owner text, lease_until timestamptz, heartbeat_at, error_code, error_message, created_at, started_at, finished_at)`

- Os estados atuais (`queued → running → completed | partial | failed | cancelled`) são mantidos.
- `unique(owner_id, document_id, idempotency_key)`, preservando a semântica de retry com a mesma chave.
- Índice de claim: `(status, priority desc, created_at) where status='queued'`.

### PROC-02: Claim e lease

- O worker executa, numa transação curta:

```sql
WITH candidate AS (
  SELECT j.id FROM jobs j
  WHERE j.status = 'queued'
    AND (SELECT count(*) FROM jobs r WHERE r.owner_id = j.owner_id AND r.status = 'running')
        < :max_concurrent_for_owner
  ORDER BY j.priority DESC, j.created_at
  FOR UPDATE SKIP LOCKED
  LIMIT 1
)
UPDATE jobs SET status='running', lease_owner=:worker, lease_until=now()+interval '60 s',
                started_at=coalesce(started_at, now()), attempt=attempt+1
FROM candidate WHERE jobs.id = candidate.id
RETURNING jobs.*;
```

- Sob concorrência, a contagem por dono pode ser excedida por um job quando dois workers fazem o claim ao mesmo tempo. Se o limite precisar ser estrito (por exemplo, em planos pagos), serialize o claim por dono com `pg_advisory_xact_lock(hashtextextended(owner_id::text, 0))` antes de atualizar.
- O worker renova o lease a cada 20 s numa thread de heartbeat e depois de cada região.
- Quando não há trabalho, o worker usa `LISTEN jobs_ready` (`NOTIFY` disparado no `INSERT`), com fallback de polling a cada 5 s. Isso elimina o polling de 2 s e o `POST /advance` atual.

### PROC-03: Recuperação de falhas

- Uma tarefa periódica devolve para `queued` os jobs `running` com `lease_until < now()` e `attempt < max_attempts`. Os que esgotaram as tentativas viram `failed` com o código `WORKER_LOST`.
- **A retomada continua de onde parou**: as regiões já gravadas em `job_regions` são puladas. Como o resultado é determinístico para o mesmo snapshot (o SHA-256 é reproduzível, conforme o M08), não há duplicação.
- Erros **determinísticos** do motor (`StageError` com `INVALID_INPUT`, `UNSUPPORTED_FEATURE` ou `LIMIT_EXCEEDED`) **não** são retentados: a região registra o resultado e o job segue. Só falhas de infraestrutura (worker morto, timeout de storage ou banco) consomem tentativas.

### PROC-04: Justiça e capacidade

- No lugar das constantes globais `MAX_JOBS=8` e `MAX_ACTIVE_JOBS=4`, entram:
  - `Limits.max_concurrent_jobs` por usuário (plano `free` = 1, aplicado no claim de PROC-02);
  - um limite de **fila por usuário** (padrão 5 jobs `queued`), com `429 QUEUE_FULL` acima disso;
  - um limite de capacidade global **por worker**: cada processo de worker executa 1 job por vez (o trabalho é CPU-bound e já usa subprocessos). A capacidade total é escalada pelo **número de processos e máquinas** (SPEC-18 INF-06).
- `priority` fica reservada para planos futuros e hoje é sempre 0.

### PROC-05: Cancelamento efetivo

- `POST /v2/jobs/{id}/cancel` grava `cancel_requested_at`. Um job `queued` vira `cancelled` na hora.
- Para um job `running`, o worker verifica o cancelamento no heartbeat. Ao detectá-lo, **encerra o subprocesso nativo em andamento** (`SIGTERM`, e `SIGKILL` depois de 2 s), descarta o resultado parcial da região corrente e marca `cancelled`. Assets de regiões já aprovadas continuam na biblioteca.
- Para isso, a execução precisa expor um **handle de cancelamento** ao `run_region`. A mudança fica no adaptador de subprocesso do produto, sem alterar a lógica do motor. Se exigir alteração em `_local_worker`, ela deve preservar o sandbox e ter um teste de segurança.
- Meta: liberação do slot em até 5 s após o pedido (medida em teste com uma região lenta artificial).

### PROC-06: Progresso

- `GET /v2/jobs/{id}` devolve `ETag` baseado em `(status, finished, updated_at)`, e o cliente envia `If-None-Match`, recebendo `304` quando nada mudou.
- O front faz polling com backoff: 1 s nos primeiros 10 s, depois 2 s e depois 5 s (no lugar dos 400 ms atuais).
- A resposta inclui `stage` da região corrente (`isolating`, `extracting`, `tracing`, `evaluating`) para a UI mostrar progresso real (SPEC-17 UX-08).
- **Opcional**: `GET /v2/jobs/{id}/events` (SSE), se medições mostrarem que o polling é um custo relevante.

### PROC-07: Inspeção assíncrona

Se a medição em F2 indicar necessidade (SPEC-15 LIB-03), `kind='inspect'` usa a mesma fila, com prioridade maior que `process` para que o usuário veja as regiões rápido.

### PROC-08: Observabilidade da fila

Métricas exportadas (SPEC-19 LCH-05):

- `jobs_queued` (gauge por kind) e `job_queue_wait_seconds` (histograma);
- `region_stage_seconds{stage, strategy}` e `region_outcome_total{status}`;
- `worker_busy` e `worker_lease_expired_total`;
- `export_seconds{format, dpi, cache}`.

Todos os rótulos são de baixa cardinalidade, sem user_id, nome de arquivo ou conteúdo.

### DLV-01: Exports como recurso

- `POST /v2/exports {asset_id | job_id, format: svg|png|pdf, layout: {width_mm, height_mm, margin_mm, dpi?, outline?}}` + `Idempotency-Key` → `202 {export_id, status}`.
- `GET /v2/exports/{id}` → `{status, download_url?}`. Quando pronto, `download_url` é uma URL assinada (60 s, `attachment`).
- Exports **baratos** (SVG sem contorno, SVG em mm e PDF de uma página) podem responder `200` síncrono com `download_url`, se ficarem abaixo de um limite de tempo configurável (padrão de 2 s). O front trata os dois casos da mesma forma.
- PNG a 300/600 DPI e PDF em lote **sempre** passam pela fila (`kind='export'`). Isso elimina o risco de timeout de request.

### DLV-02: Chave de conteúdo

`export_key = sha256(asset_sha256 ‖ format ‖ width_mm ‖ height_mm ‖ margin_mm ‖ dpi ‖ outline ‖ RENDERER_VERSION)`, sendo `RENDERER_VERSION` a versão do Typst, do resvg e do código de impressão.

### DLV-03: Deduplicação e cache

- `exports_cache(export_key pk, owner_id, blob_key, size_bytes, created_at, expires_at)`, com escopo **por usuário**: a mesma chave de usuários diferentes gera entradas diferentes, para não vazar existência de conteúdo entre contas.
- Pedido com chave já pronta → resposta imediata. Pedido com chave em andamento → retorna o mesmo `export_id` (deduplicação).
- Expira em 7 dias (SPEC-15 LIB-07). A autorização é checada no pedido **e** antes de emitir a URL assinada.

### DLV-04: Limites

Os limites de saída atuais continuam: 16.384 px por lado e 144 MP a 600 DPI, além do limite de bytes codificados. O DPI máximo vem de `Limits.max_print_dpi`, e exports de impressão exigem email verificado conforme `Limits`.

## 5. Aceitação

- **Equivalência:** para os fixtures sintéticos de M08 (PDF de quatro logos e PNG transparente), os resultados por região (SHA-256 do SVG, relatório de qualidade e ordem) são iguais aos da implementação atual.
- **Falha de worker:** matar o processo durante a região 2 de 4 → outro worker retoma, as regiões 1 e 2 não são refeitas se já gravadas, e o job termina `completed`.
- **Cancelamento:** com uma região artificialmente lenta, o slot é liberado em ≤ 5 s, e não aparece nenhum resultado depois do cancelamento (inclusive na corrida em que o worker termina junto com o cancelamento).
- **Justiça:** o usuário A enfileira 5 jobs longos e o usuário B enfileira 1; com 2 workers, o job de B começa antes do 3º job de A.
- **Exports:** o segundo pedido idêntico de PNG A2 a 300 DPI responde em < 1 s (p95 em 20 repetições). Dois pedidos simultâneos idênticos geram um único render.
- **Carga:** 20 usuários simulados (k6 ou Locust) fazendo upload, processamento e export de fixtures sintéticos por 15 min, sem `500` nem `429` global, e com p95 de espera na fila reportado.

## 6. Deixado para quem implementar

- O mecanismo exato do handle de cancelamento no adaptador de subprocesso.
- Medir se vale reutilizar o preparo da página entre regiões (passo 2 do backend-remodeling) dentro do `runner`.
