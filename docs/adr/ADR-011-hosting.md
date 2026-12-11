# ADR-011: Hospedagem da API e do worker

Status: proposto (2026-12-11), pendente do spike INF-01 · Spec: [SPEC-18](../../specs/SPEC-18-infrastructure.md)

## Contexto

Os workers nativos (PyMuPDF, Pillow, VTracer, resvg, Typst) processam arquivos enviados por desconhecidos e rodam sob **Landlock ABI ≥ 3 + seccomp** ([ADR-006](ADR-006-local-worker-security.md)). A API e o worker se recusam a iniciar sem isso. Na Vercel, o daemon só roda em Production, cada request tem duração máxima de Function e os binários ficam no Postgres.

## Decisão

- **API e worker no Fly.io** (MicroVMs Firecracker com kernel próprio), na região `gru`, a partir de uma imagem com dois process groups.
- **Plano B: VPS** (Hetzner/DigitalOcean) com Debian 12/13, Docker e Caddy/Coolify, onde o kernel está sob nosso controle. Kernels Debian já passaram nos testes de sandbox deste repositório.
- **Neon** (Postgres, `sa-east-1`), **Cloudflare R2** (objetos, sem custo de egress) e front estático em **Cloudflare Pages ou Vercel**.
- A escolha final depende do **spike INF-01**: rodar `check_worker_sandbox`, `tests/security` e os fixtures de M08 no host. Os resultados (kernel, ABI do Landlock e tempos) serão registrados aqui.

## Alternativas avaliadas

| Provedor | Avaliação |
|---|---|
| Vercel (atual) | Mantida só para o front. Para a API e o worker, o daemon só em Production e o limite de duração não atendem a exports pesados nem a uma fila de produção |
| **Railway** | **Descartado.** A própria Railway, em respostas no fórum, não garante quando o Landlock estará disponível, e há relatos de capacidades de kernel diferentes entre deploys. Não é permitido modificar o perfil de seccomp. Rodar lá exigiria desligar o sandbox, o que não é aceitável num serviço público que processa arquivos de terceiros |
| Google Cloud Run gen2 | Viável em tese (microVM com "compatibilidade Linux completa", seccomp citado), mas a documentação não menciona Landlock. Fica como terceira opção, se Fly e VPS falharem |
| Render | Não avaliado em profundidade. Se for considerado, passa pelo mesmo spike |

## Consequências

- O front sai do container. O `Dockerfile` raiz fica apenas para auto-hospedagem em um único container.
- `vercel.json` (services e daemons) é removido depois da migração.
- Sem o spike aprovado, não há lançamento (SPEC-19).
