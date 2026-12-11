# ADR-009: Monólito modular para o produto web

Status: proposto (2026-12-11) · Substitui o ADR-005 no produto hospedado · Spec: [SPEC-14](../../specs/SPEC-14-backend-architecture.md)

## Contexto

O ADR-005 definiu um protótipo local: workspace anônimo com Bearer em memória, um processo e estado efêmero. A versão hospedada acrescentou Postgres, mas manteve o modelo de um único dono, limites globais e duas implementações de persistência (memória e Postgres). Para lançar como produto, precisamos de usuários, persistência, fila multiusuário e operação em produção, com um time pequeno.

## Decisão

Manter **um único código e uma única imagem**, executada como dois processos (`api` e `worker`). O pacote `product/` é organizado em módulos de domínio (`identity`, `library`, `processing`, `delivery`, `storage`, `entitlements`) sobre um `platform` compartilhado, com fronteiras verificadas por teste. O Postgres é a única fonte de metadados e de fila. Os binários vão para um object storage. Uma nova API `/v2` modela recursos por usuário. O motor e seus contratos v1 não mudam.

## Alternativas consideradas

- **Microsserviços** (auth, API e worker separados): dão isolamento de deploy, mas triplicam pipelines, observabilidade e contratos internos sem um gargalo que justifique. Descartado para agora. As fronteiras de módulo permitem extrair `identity` ou `processing` depois.
- **Auth gerenciado** (Clerk, Auth0, Supabase Auth): seria o mais rápido de entregar, mas foi pedido JWT + cookies sob nosso controle, e ele traz custo por usuário ativo e dependência de terceiro. Descartado. O módulo `identity` isola a decisão.
- **Fila externa** (Redis/RQ, SQS): um componente a mais para operar. A fila no Postgres com `SKIP LOCKED` atende ao volume previsto e mantém a consistência transacional entre resultado, asset e uso (SPEC-15 LIB-10).

## Consequências

- Transição em etapas: `/v1` e `/v2` convivem até o front migrar (SPEC-14 BE-08).
- As implementações em memória (`Registry`, `Jobs`, `HostedSessions`) são removidas, e os testes usam Postgres real ou fakes das portas.
- O CLI `logo-vectorize` e o modo local continuam sem conta.
