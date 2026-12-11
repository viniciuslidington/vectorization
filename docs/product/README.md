# Produto web: revisão, plano e specs

Documentos que preparam o lançamento do editor de vetorização como produto web multiusuário. Ordem de leitura:

1. [Revisão de arquitetura](00-revisao-arquitetura.md): estado atual, lacunas, riscos e bloqueadores.
2. [Roadmap](01-roadmap.md): eixos, fases F0–F4, dependências, gates e a pendência de lançamento.
3. Specs por eixo:

| Eixo | Spec | Assunto |
|---|---|---|
| A. Identidade | [SPEC-13](../../specs/SPEC-13-identity.md) | Contas, email/senha, Google, JWT + refresh em cookies, CSRF, rate limit |
| B. Back-end | [SPEC-14](../../specs/SPEC-14-backend-architecture.md) | Monólito modular, settings, Alembic, pool, API `/v2` |
| C. Biblioteca | [SPEC-15](../../specs/SPEC-15-library-storage.md) | Projetos, histórico, R2, retenção, cotas e uso (gancho para cobrança) |
| D. Processamento | [SPEC-16](../../specs/SPEC-16-processing-delivery.md) | Fila com lease, justiça, cancelamento, exports assíncronos com cache |
| E. UI/UX | [SPEC-17](../../specs/SPEC-17-frontend-ux.md) | App shell, design system, editor decomposto, modos simples/avançado |
| F. Infra | [SPEC-18](../../specs/SPEC-18-infrastructure.md) | Fly.io/VPS, ambientes, CI/CD, backup, custos |
| G. Lançamento | [SPEC-19](../../specs/SPEC-19-launch-readiness.md) | Licença AGPL, LGPD, abuso, observabilidade, segurança |

4. Decisões: [ADR-009](../adr/ADR-009-product-modular-monolith.md) (monólito modular), [ADR-010](../adr/ADR-010-authentication-jwt-cookies.md) (JWT + cookies), [ADR-011](../adr/ADR-011-hosting.md) (hospedagem).

Pagamento fica fora deste conjunto. A SPEC-15 define `Entitlements` e `usage_events` como pontos de extensão para a futura spec de cobrança.
