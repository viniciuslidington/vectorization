# SPEC-15: Biblioteca, armazenamento, retenção e cotas

Status: proposta · Eixo C · Fase F2 · Depende de SPEC-13 e SPEC-14

## 1. Objetivo

Dar a cada usuário uma **biblioteca persistente**: projetos que agrupam documentos enviados, seleções editadas, jobs e logos aprovados. Ela precisa sobreviver a reloads, troca de dispositivo e reinício do servidor. Os binários saem do Postgres e vão para um **object storage**. As regras de retenção e as cotas passam a ser configuráveis por plano, deixando pronto o ponto de extensão para a futura spec de cobrança.

## 2. Não-objetivos

- Compartilhamento entre usuários, links públicos e equipes.
- Cobrança, checkout e planos pagos (fica só a porta `Entitlements`).
- Versionamento de assets além do histórico de seleções e jobs.

## 3. Modelo de domínio

```mermaid
erDiagram
  USER ||--o{ PROJECT : possui
  PROJECT ||--o{ DOCUMENT : contém
  DOCUMENT ||--o{ SELECTION_REVISION : "histórico de edição"
  DOCUMENT ||--o{ JOB : processa
  JOB ||--o{ JOB_REGION : "resultado por região"
  JOB_REGION |o--o| ASSET : "aprovado gera"
  PROJECT ||--o{ ASSET : "biblioteca"
  USER ||--o{ USAGE_EVENT : consome
```

| Termo | Significado |
|---|---|
| **Projeto** | Pasta nomeada pelo usuário. Por padrão, o upload cria um projeto com o nome do arquivo |
| **Documento** | Um arquivo enviado (PDF, PNG, JPEG ou WebP), com a inspeção, as detecções imutáveis e as prévias |
| **Revisão de seleção** | O estado editável das regiões (como hoje), agora com histórico: cada `PUT` gera uma revisão nova |
| **Job** | O processamento de um snapshot de seleção (SPEC-16) |
| **Asset** | Um SVG aprovado, com nome editável, que aparece na biblioteca e pode ser exportado novamente sem reprocessar |

## 4. Requisitos

### LIB-01: Porta `BlobStore`

```python
class BlobStore(Protocol):
    def put(
        self, key: BlobKey, data: bytes | BinaryIO, *, content_type: str, sha256: str
    ) -> None: ...
    def get(self, key: BlobKey) -> bytes: ...  # para workers e motor
    def open(self, key: BlobKey) -> BinaryIO: ...  # streaming
    def delete_prefix(self, prefix: str) -> int: ...
    def signed_url(
        self,
        key: BlobKey,
        *,
        ttl_s: int,
        filename: str | None,
        disposition: Literal["inline", "attachment"],
    ) -> str: ...
```

- Adaptadores: `S3BlobStore` (Cloudflare R2 ou qualquer S3), `FsBlobStore` (dev, em diretório configurável) e `MemoryBlobStore` (testes).
- As chaves são geradas **pelo servidor** e nunca incluem o nome do arquivo do usuário: `u/{user_id}/d/{document_id}/source`, `.../preview/{page}.png`, `.../artifact/{name}`, `u/{user_id}/a/{asset_id}.svg`, `u/{user_id}/x/{export_key}`.
- O bucket é **privado**. O acesso direto acontece apenas por URL assinada de curta duração (60 s), emitida depois da checagem de autorização.
- `put` grava o objeto completo, verifica o `sha256` e só depois o registro de metadados é confirmado no banco. Se a gravação no banco falhar, o objeto órfão é removido pela purga (LIB-08).

### LIB-02: Projetos

| Rota | Comportamento |
|---|---|
| `GET /v2/projects?cursor&limit&q` | Lista paginada por `updated_at desc`, com busca por nome |
| `POST /v2/projects {name}` | Cria |
| `GET /v2/projects/{id}` | Detalhe: documentos, contagem de assets e último job |
| `PATCH /v2/projects/{id} {name}` | Renomeia |
| `DELETE /v2/projects/{id}` | Exclusão lógica (`deleted_at`). Some da lista na hora, e a purga física acontece em LIB-08 |

Tabela `projects(id uuid pk, owner_id fk users, name text, created_at, updated_at, deleted_at null)`, com índice `(owner_id, updated_at desc) where deleted_at is null`.

### LIB-03: Documentos e upload

- O upload direto continua para arquivos ≤ 4 MiB: `POST /v2/projects/{id}/documents` (corpo binário). Isso mantém o contrato atual de bytes brutos, limites por stream e validação pelo M01.
- Arquivos maiores, até o limite do plano (padrão de 25 MiB), usam **upload direto ao storage**:
  1. `POST /v2/uploads {project_id, size, sha256}` → `{upload_id, url, headers}` (URL assinada de `PUT` válida por 10 min, com `Content-Length` fixo).
  2. O navegador faz `PUT` no R2.
  3. `POST /v2/uploads/{id}/complete` → a API baixa o objeto, confere tamanho e hash, roda a inspeção (M01 + M02 em sandbox) e cria o documento.
  - Isso substitui as tabelas `vec_upload`/`vec_chunk`. O bucket de upload tem uma regra de ciclo de vida que apaga objetos `uploads/` não concluídos em 24 h.
- A **inspeção** de documentos grandes pode passar do tempo razoável de uma request. Se o tempo p95 medido passar de 10 s, a inspeção vira um job do tipo `inspect` (SPEC-16) e o documento nasce com `status=inspecting`. O front já sabe consultar o status.
- Tabela `documents(id, project_id, owner_id, filename_display text, source_format, size_bytes, sha256, status, page_count, document_json jsonb, detections_json jsonb, created_at, deleted_at)`. As prévias e os inventários ficam no `BlobStore`. O `filename_display` é apenas para exibição, sanitizado e com no máximo 200 caracteres.

### LIB-04: Seleções versionadas

- `GET /v2/documents/{id}/selection` → revisão atual.
- `PUT /v2/documents/{id}/selection {revision, regions[]}` → a mesma semântica de hoje (409 `REVISION_CONFLICT`, validação contra as detecções originais) e grava uma nova linha em `selection_revisions(document_id, revision, payload jsonb, actor_id, created_at)`.
- `GET /v2/documents/{id}/selection/history?limit` para "desfazer" no editor (SPEC-17 UX-07).
- Retenção do histórico: as últimas 50 revisões por documento.

### LIB-05: Assets (biblioteca de logos)

- Quando um job aprova uma região, cria-se `assets(id, owner_id, project_id, document_id, job_id, region_id, name, sha256, size_bytes, view_box jsonb, strategy, quality jsonb, blob_key, created_at, deleted_at)`.
- O `name` padrão é `"{projeto} – logo {n}"` e pode ser editado.
- Rotas:
  - `GET /v2/assets?project_id&cursor`
  - `GET /v2/assets/{id}`
  - `PATCH /v2/assets/{id} {name}`
  - `DELETE /v2/assets/{id}`
  - `GET /v2/assets/{id}/svg` → `302` para uma URL assinada (`attachment`, com nome sanitizado)
  - `GET /v2/assets/{id}/preview` → URL assinada `inline`, servida como `image/svg+xml` e exibida só via `<img>`
- O asset é **independente do job**. Apagar ou reprocessar o job não apaga assets já aprovados.

### LIB-06: Autorização

- Toda consulta inclui `owner_id = :user_id`. Recurso alheio, apagado ou inexistente responde **404** (mesma regra do ADR-005).
- As URLs assinadas só são emitidas depois dessa checagem, e cada uma vale para um único objeto.
- Teste obrigatório: uma matriz de usuários (A, B) × todas as rotas `/v2` de recurso, em que B nunca recebe 200 com recurso de A.

### LIB-07: Retenção

Política inicial do plano `free`, configurável em `Entitlements`:

| Dado | Retenção | Motivo |
|---|---|---|
| Arquivo original, prévias e inventários | 30 dias após o último acesso ao documento (24 h se o email não estiver verificado) | Arquivos de clientes são sensíveis e caros; o original só é necessário para reprocessar |
| Assets aprovados (SVG) | Enquanto a conta existir, dentro da cota de armazenamento | São o produto que o usuário quer guardar |
| Exports de impressão (PDF/PNG) | 7 dias (cache, SPEC-16 DLV-03) | Podem ser regenerados a partir do asset |
| Histórico de jobs | 90 dias | Suporte e diagnóstico |

Quando o original expira, o documento fica `status=archived`: a seleção e os assets continuam visíveis, mas reprocessar pede um novo upload. A UI explica isso (SPEC-17).

### LIB-08: Purga

- Uma tarefa periódica do worker, a cada 15 min, com lock de linha, percorre:
  - itens com `deleted_at` há mais de 24 h (janela de "desfazer");
  - documentos com o original vencido;
  - usuários `pending_deletion`;
  - objetos órfãos (chave em storage sem linha no banco, varrida por prefixo uma vez por dia).
- A exclusão é **idempotente**: primeiro os blobs (`delete_prefix`), depois as linhas. Métricas: itens e bytes purgados.
- Exclusão de conta: tudo sob `u/{user_id}/` é apagado em até 30 dias. Os backups do banco seguem a retenção do provedor, o que é documentado na política de privacidade (SPEC-19).

### LIB-09: `Entitlements` (ponto de extensão para cobrança)

```python
@dataclass(frozen=True)
class Limits:
    max_file_bytes: int  # 25 MiB
    max_pages: int  # 20
    monthly_regions: int  # ex.: 50 regiões processadas/mês
    max_concurrent_jobs: int  # 1
    storage_bytes: int  # ex.: 200 MiB de assets
    source_retention_days: int  # 30
    max_print_dpi: int  # 300 (600 em planos futuros)
    print_exports_require_verified_email: bool  # True


class Entitlements(Protocol):
    def limits_for(self, user_id: UserId) -> Limits: ...
```

- Implementação inicial: `StaticEntitlements` lê o plano de `user_plans(user_id, plan, updated_at)` (todo mundo `free`) e os limites de uma tabela de constantes no código.
- **Todos** os pontos de checagem passam por `entitlements.check(user, Action.X)`, que levanta `402 QUOTA_EXCEEDED` com `{limit, used, resets_at}`: upload, criação de job, export e armazenamento. Na criação de job, as regiões ainda não processadas de jobs na fila ou em execução contam como usadas; cancelar o job as devolve.
- Os números da tabela acima são **propostas** para validar com o produto antes do lançamento.

### LIB-10: Medição de uso

- `usage_events(id, user_id, kind, quantity, ref_id, at)` com `kind ∈ {document_uploaded, region_processed, region_approved, export_generated, storage_delta}`.
- O registro acontece **na mesma transação** do fato (por exemplo, `region_processed` grava junto com o resultado da região), para que a cobrança futura nunca divirja do que aconteceu.
- `usage_counters(user_id, period yyyymm, kind, total)` é atualizado de forma incremental para checar cotas rapidamente. `GET /v2/me/usage` alimenta a UI de consumo.

## 5. Aceitação

- Cenário de persistência: upload → editar a seleção → processar → fechar o navegador → novo login em outro navegador → projeto, seleção (revisão N) e assets presentes → baixar o SVG com hash igual ao do job.
- Após a migração do F2, nenhum `bytea` é gravado no Postgres (verificado por teste que inspeciona o schema).
- A matriz de autorização da LIB-06 está verde.
- Retenção: com relógio avançado, o original some do storage, o documento vira `archived` e os assets continuam baixáveis.
- Cota: o 51º processamento de região no mês responde `402 QUOTA_EXCEEDED` com `resets_at`.
- Exclusão de conta: depois da purga, não resta nenhum objeto `u/{user_id}/` nem linha com o `user_id`, exceto `audit_events` anonimizados.

## 6. Decisões em aberto para o produto

- Valores finais da tabela `Limits` do plano gratuito.
- Se assets de contas inativas há mais de 12 meses devem expirar (impacto em custo versus confiança do usuário).
