# ADR-010: Autenticação com JWT de acesso e refresh rotativo em cookies

Status: proposto (2026-12-11) · Spec: [SPEC-13](../../specs/SPEC-13-identity.md)

## Contexto

O produto precisa de contas individuais com email/senha e Google. O front é um export estático servido por CDN, e a API fica em outro host do mesmo site (`vetoriza.app` / `api.vetoriza.app`). A decisão do produto é usar JWT e cookies.

## Decisão

- **JWT de acesso** HS256 de 10 minutos no cookie `__Host-vz_at` (`HttpOnly; Secure; SameSite=Lax`), com `sub`, `sid` e `ver`, sem dados pessoais. A validação é local, sem ir ao banco, e a rotação de chaves acontece por `kid`.
- **Refresh token opaco** (não JWT) no cookie `__Secure-vz_rt` (`Path=/v2/auth; SameSite=Strict`), armazenado como HMAC em `auth_sessions`. Ele é **rotacionado a cada uso**, e o reuso fora de uma janela de 20 s revoga a família inteira.
- **CSRF**: checagem de `Origin` mais o cabeçalho `X-CSRF-Token` derivado do `sid`, entregue pela API em `GET /v2/auth/session`.
- **Google** via OIDC (authorization code + PKCE + state + nonce) no back-end, com vínculo automático só quando o Google atesta o email.
- Senhas com **Argon2id**.

## Por que JWT só no acesso

O JWT evita uma consulta ao banco em cada request e tem vida curta. O refresh precisa ser revogável individualmente, ter detecção de reuso e logout global, e isso exige estado no servidor. Um refresh em JWT precisaria de uma lista de revogação de qualquer forma.

## Por que HS256

Existe um único emissor e um único verificador (a própria API). Uma chave simétrica com `kid` é suficiente e mais simples. Se outro serviço precisar validar tokens sem poder emiti-los, a migração para EdDSA é feita pelo mesmo mecanismo de `kid`.

## Por que cookies e não `localStorage`

Cookies `HttpOnly` não são legíveis por JavaScript, o que reduz o impacto de um XSS. O custo é tratar o CSRF, coberto por `SameSite` + `Origin` + token.

## Consequências

- O front usa `fetch` com `credentials: "include"`, e a API precisa de CORS com credenciais para uma allowlist exata.
- O front e a API **precisam** ficar no mesmo domínio registrável. Domínios diferentes tornariam os cookies de terceiros e quebrariam a sessão em navegadores com bloqueio de cookies de terceiros.
- A `VECTORIZATION_ACCESS_KEY` e os Bearer de workspace deixam de existir no produto hospedado.
