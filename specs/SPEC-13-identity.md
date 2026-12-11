# SPEC-13: Identidade, autenticação e sessão (JWT + cookies)

Status: proposta · Eixo A · Fase F1 · Depende de SPEC-14 (BE-01..05) · Decisão: [ADR-010](../docs/adr/ADR-010-authentication-jwt-cookies.md)

Substitui, no produto hospedado, a chave compartilhada `VECTORIZATION_ACCESS_KEY` (`product/auth.py`, `database/sessions.py`) e o Bearer de workspace (`http/access.py`). O CLI e o desenvolvimento local continuam podendo rodar sem conta (`AUTH_MODE=local`).

## 1. Objetivo

Permitir que qualquer pessoa crie uma conta com **email e senha** ou com **Google** e mantenha uma sessão segura no navegador. A sessão usa um **JWT de acesso de vida curta** e um **refresh token opaco e rotativo**, ambos em **cookies `HttpOnly`**. Isso deve funcionar com o front estático e a API em subdomínios do mesmo site.

## 2. Não-objetivos

- MFA/TOTP e passkeys. O schema deixa espaço (`users.mfa_enabled`), mas a implementação fica para depois.
- Outros provedores OAuth (Apple, GitHub). O vínculo de contas é genérico por `provider`.
- Papéis administrativos, equipes e organizações.
- Chaves de API para integrações.

## 3. Topologia de domínio e cookies

```
https://vetoriza.app          → front estático (CDN)
https://api.vetoriza.app      → FastAPI (cookies emitidos aqui, host-only)
```

Os dois hosts são **same-site** (mesmo domínio registrável). Por isso, cookies `SameSite=Lax` emitidos pela API vão junto nas chamadas `fetch(..., { credentials: "include" })` feitas pelo front. O nome de domínio é ilustrativo e é definido na SPEC-18.

| Cookie | Conteúdo | Atributos | Vida |
|---|---|---|---|
| `__Host-vz_at` | JWT de acesso | `HttpOnly; Secure; SameSite=Lax; Path=/` | 10 min (`Max-Age=600`) |
| `__Secure-vz_rt` | Refresh token opaco | `HttpOnly; Secure; SameSite=Strict; Path=/v2/auth` | Até 30 dias de inatividade, no máximo 90 dias absolutos |

O cookie de refresh usa `Path=/v2/auth` para que **só** viaje nas rotas de autenticação. O prefixo `__Host-` não admite `Path` diferente de `/`, por isso o refresh usa `__Secure-`. Nenhum cookie define `Domain`.

## 4. Requisitos

### AUTH-01: Modelo de dados

Migração Alembic criando:

| Tabela | Colunas principais | Observações |
|---|---|---|
| `users` | `id uuid pk`, `email citext unique`, `email_verified_at timestamptz null`, `password_hash text null`, `display_name text`, `status text` (`active`/`disabled`/`pending_deletion`), `token_version int default 0`, `created_at`, `updated_at`, `last_login_at` | `password_hash` é nulo para contas só com Google |
| `oauth_accounts` | `id`, `user_id fk`, `provider text`, `subject text`, `email_at_link citext`, `created_at` | `unique(provider, subject)` |
| `auth_sessions` | `id uuid pk` (= `sid`), `user_id fk`, `family_id uuid`, `refresh_hash bytea unique`, `previous_hash bytea null`, `created_at`, `last_used_at`, `idle_expires_at`, `absolute_expires_at`, `revoked_at null`, `revoked_reason text null`, `user_agent text`, `ip_prefix inet` | Uma linha por dispositivo. Rotação atualiza `refresh_hash` |
| `auth_tokens` | `id`, `user_id fk`, `purpose` (`verify_email`/`reset_password`), `token_hash bytea unique`, `expires_at`, `used_at null` | Tokens de uso único |
| `auth_attempts` | `key text` (por exemplo `login:ip:<prefixo>`, `login:email:<hash>`), `window_start`, `count` | Contadores de rate limiting |
| `audit_events` | `id`, `user_id null`, `action`, `at`, `ip_prefix`, `meta jsonb` | Sem senha, token ou email em claro em `meta` |

Tokens (refresh, verificação e reset) **nunca** são armazenados em claro. Guarda-se `HMAC-SHA256(AUTH_TOKEN_PEPPER, token)`.

### AUTH-02: Cadastro com email e senha

`POST /v2/auth/register` `{ email, password, display_name? }`

- O email é normalizado (trim e lowercase) e validado.
- A senha tem entre 10 e 128 caracteres e não pode estar na lista local das 10 mil senhas mais comuns. A checagem de vazamento via HIBP (k-anonimato) fica como opção desligada por padrão, porque envia um prefixo de hash para terceiros (ver SPEC-19).
- O hash usa **Argon2id** (`argon2-cffi`), com parâmetros iniciais `time_cost=3`, `memory_cost=64 MiB`, `parallelism=1`, calibrados para cerca de 250 ms no host de produção. Os parâmetros ficam no próprio hash, e o rehash é transparente no login.
- Email novo: `201`, a conta é criada, o email de verificação (AUTH-07) é enviado e **a sessão é aberta na hora** (o usuário entra logado com `email_verified=false`). Os recursos que exigem verificação estão em AUTH-07.
- Email já cadastrado: `409 EMAIL_TAKEN`, com a mensagem "Já existe uma conta com este email. Entre ou recupere a senha."
- **Troca consciente:** entrar logado logo após o cadastro torna impossível esconder se um email existe nesta rota. Aceitamos essa enumeração no cadastro em favor do primeiro uso sem fricção e a mitigamos com o rate limit de cadastro (AUTH-13) e o CAPTCHA por flag (SPEC-19 LCH-04). Login e recuperação continuam sem enumeração.
- Com `SIGNUP_MODE=invite` (beta fechado), exige `invite_code` válido.

### AUTH-03: Login com email e senha

`POST /v2/auth/login` `{ email, password }`

- Sucesso: `204`, emite os dois cookies (AUTH-05) e registra `audit_events(login)`.
- Falha: `401 INVALID_CREDENTIALS`, com a **mesma mensagem e tempo aproximado** para email inexistente e senha errada. Quando o usuário não existe, executa-se a verificação contra um hash fictício.
- Conta `disabled` ou `pending_deletion`: o mesmo `401`.
- Conta só-Google sem senha: o mesmo `401`. A UI oferece "Entrar com Google" ao lado.

### AUTH-04: JWT de acesso

- Algoritmo **HS256** com chaveiro `AUTH_JWT_KEYS` (lista de `{kid, secret}` com 256 bits ou mais). O cabeçalho carrega `kid`. Assina-se com a primeira chave e verifica-se com qualquer uma da lista, o que permite rotação sem derrubar sessões.
- Claims: `iss=AUTH_ISSUER`, `aud="vetoriza-api"`, `sub=<user_id>`, `sid=<auth_sessions.id>`, `ver=<users.token_version>`, `iat`, `nbf`, `exp=iat+600`, `jti`. **Sem email, nome ou plano.**
- Validação com PyJWT: `algorithms=["HS256"]` fixo, `aud` e `iss` obrigatórios, `leeway=30s`. Tokens com `alg` diferente são rejeitados.
- Por padrão, a validação **não consulta o banco** em cada request. Revogação imediata acontece por: (a) expiração curta; (b) `ver` comparado com `users.token_version`, mantido num cache em processo de 30 s; (c) em rotas sensíveis (troca de senha, exclusão de conta, export de dados), checagem de `auth_sessions.revoked_at` no banco.
- Token expirado ou ausente → `401` com `code=TOKEN_EXPIRED` ou `AUTH_REQUIRED`. O front diferencia os dois (ver UX-03).

### AUTH-05: Emissão e rotação do refresh

`POST /v2/auth/refresh` (sem corpo; lê `__Secure-vz_rt`)

1. Calcula o HMAC do token e procura em `auth_sessions.refresh_hash` (com `FOR UPDATE`).
2. Se encontrar uma sessão ativa e dentro dos prazos: gera um novo token aleatório de 32 bytes, move o hash atual para `previous_hash`, grava o novo, atualiza `last_used_at` e `idle_expires_at=now()+30d` e emite os dois cookies novos.
3. **Detecção de reuso:** se o hash bater com o `previous_hash` de alguma sessão, alguém está usando um token já rotacionado. A **família inteira** é revogada (`revoked_reason='reuse_detected'`), os cookies são apagados e a resposta é `401 SESSION_REVOKED`. Exceção de **graça de 20 s**: se `previous_hash` bate e a rotação ocorreu há menos de 20 s, é provável uma corrida entre abas. Nesse caso, responde `204` reemitindo apenas o JWT de acesso, sem rotacionar de novo.
4. Hash desconhecido → `401 AUTH_REQUIRED` e apaga os cookies.

### AUTH-06: Logout

- `POST /v2/auth/logout`: revoga a sessão atual e apaga os cookies. É idempotente.
- `POST /v2/auth/logout-all`: revoga todas as sessões do usuário e incrementa `users.token_version`.
- `GET /v2/auth/sessions` lista os dispositivos (user agent resumido, último uso e cidade aproximada, se houver). `DELETE /v2/auth/sessions/{id}` revoga um deles.

### AUTH-07: Verificação de email

- Token aleatório de 32 bytes, validade de 24 h e uso único, enviado como link `https://<front>/verificar-email?token=…`. A página do front faz `POST /v2/auth/verify-email {token}`. Nunca se verifica via `GET` direto na API, porque scanners de email abririam o link.
- Reenvio: `POST /v2/auth/verify-email/resend`, limitado a 3 por hora por usuário.
- **Política para quem ainda não verificou o email** (decisão proposta): pode usar o editor e processar até a cota do plano gratuito, mas **não pode** baixar exports de impressão nem ter retenção maior que 24 h. Isso reduz o abuso com contas descartáveis sem travar o primeiro uso. O valor é configurável em `Entitlements` (SPEC-15).

### AUTH-08: Recuperação e troca de senha

- `POST /v2/auth/password/forgot {email}` → sempre `202`. Se a conta existir, envia link com validade de 1 h e uso único.
- `POST /v2/auth/password/reset {token, password}` → define a nova senha, **revoga todas as sessões**, incrementa `token_version`, marca o email como verificado (quem recebeu o link controla a caixa) e cria uma sessão nova.
- `PUT /v2/me/password {current_password, new_password}` exige a senha atual. Revoga as outras sessões e mantém a atual.
- Contas só-Google podem **definir** uma senha pelo fluxo de recuperação.

### AUTH-09: Login com Google (OIDC)

Fluxo *authorization code* com **PKCE**, `state` e `nonce`, executado no servidor:

1. `GET /v2/auth/oauth/google/start?return_to=/app` → gera `state`, `nonce` e `code_verifier`. Guarda os três num cookie temporário `__Secure-vz_oauth` (`HttpOnly; SameSite=Lax; Path=/v2/auth/oauth; Max-Age=600`), assinado e cifrado (AES-GCM com `AUTH_COOKIE_KEY`). Responde `302` para o endpoint de autorização do Google com `scope=openid email profile`.
2. `GET /v2/auth/oauth/google/callback?code&state` → confere o `state`, troca o `code` com o `code_verifier`, valida o `id_token` (assinatura via JWKS do Google com cache, `iss`, `aud=GOOGLE_CLIENT_ID`, `exp`, `nonce`) e exige `email_verified=true`.
3. Resolve a conta (AUTH-10), emite os cookies de sessão e responde `302` para `return_to`. `return_to` só aceita caminhos relativos de uma allowlist (`/app`, `/app/...`), para evitar open redirect.
4. Em qualquer erro, redireciona para `/entrar?erro=google` sem detalhes técnicos na URL.

Biblioteca sugerida: `authlib` (cliente OIDC) ou `httpx` + `PyJWT[crypto]` com `PyJWKClient`. A escolha fica com quem implementar, desde que os testes da seção 6 passem.

### AUTH-10: Vínculo de contas

| Situação | Ação |
|---|---|
| `(google, sub)` já vinculado | Entra na conta vinculada |
| Não vinculado e nenhum usuário com esse email | Cria o usuário (`email_verified_at=now()`, sem senha) e o vínculo |
| Não vinculado e existe usuário **verificado** com esse email | Vincula automaticamente (o Google atesta a posse do email) e registra `audit_events(oauth_linked)` |
| Não vinculado e existe usuário **não verificado** com esse email | Vincula, marca o email como verificado, **remove a senha** e revoga as sessões existentes. Isso impede que alguém pré-registre o email de outra pessoa. Envia um email informando |

Desvincular (`DELETE /v2/me/oauth/google`) só é permitido se o usuário tiver senha definida.

### AUTH-11: CSRF e origem

- Todas as rotas não-GET exigem um cabeçalho `Origin` igual a um dos valores de `APP_ORIGINS` (allowlist exata). Isso reaproveita a lógica de `http/policy.py`.
- Além disso, exigem o cabeçalho `X-CSRF-Token` igual a `HMAC(AUTH_CSRF_KEY, sid)`. O front obtém esse valor em `GET /v2/auth/session` e o mantém **em memória**. Como o front e a API estão em hosts diferentes, o padrão *double-submit cookie* não funciona: o JS do front não lê cookies do host da API. Por isso o token é entregue no corpo da resposta.
- Rotas de autenticação sem sessão (`register`, `login`, `forgot`, `reset`, `refresh`) dispensam o CSRF, mas não a checagem de `Origin`.

### AUTH-12: CORS

- Usa `CORSMiddleware` com `allow_origins=APP_ORIGINS` (sem curinga), `allow_credentials=True`, métodos `GET, POST, PUT, PATCH, DELETE` e cabeçalhos `Content-Type, X-CSRF-Token, Idempotency-Key`.
- O preflight tem `max_age=600`.
- Os ambientes de preview usam uma allowlist por regex restrita ao padrão de URL do provedor do front, **somente** com `ENV=preview`.

### AUTH-13: Rate limiting e proteção contra força bruta

| Chave | Limite | Ação ao exceder |
|---|---|---|
| Login por IP (/24 em IPv4, /56 em IPv6) | 20 por 10 min | `429` com `Retry-After` |
| Login por email (hash) | 5 falhas por 15 min | Atraso progressivo e `429`, sem revelar se a conta existe |
| Cadastro por IP | 5 por hora | `429` (CAPTCHA opcional na SPEC-19) |
| `forgot`/`resend` por email | 3 por hora | `202` silencioso |
| `refresh` por sessão | 60 por hora | `429` |

A implementação inicial usa `auth_attempts` no Postgres (janela fixa). A porta `RateLimiter` permite trocar por Redis depois.

### AUTH-14: Dependências de autorização na API

- `current_user: Annotated[User, Depends(require_user)]` lê o cookie `__Host-vz_at` e, como fallback para testes e CLI, `Authorization: Bearer`. Valida o JWT (AUTH-04) e devolve `User(id, email_verified, token_version)`.
- `require_verified_user` para rotas que exigem email verificado.
- Todas as consultas de recurso filtram por `owner_id = current_user.id`. Recurso alheio responde `404 NOT_FOUND`, mantendo a regra atual do ADR-005.
- `GET /v2/auth/session` → `{ authenticated, user: { id, email, display_name, email_verified, has_password, providers[] }, csrf_token }`. Esse endpoint não exige sessão válida (responde `authenticated:false`).

### AUTH-15: Conta e exclusão (LGPD)

- `GET /v2/me` e `PATCH /v2/me {display_name}`.
- `DELETE /v2/me {password | reauth via Google}` → `status='pending_deletion'`, revoga todas as sessões e agenda a purga (SPEC-15 LIB-08). A conta é removida de fato em até 30 dias. Login durante esse período mostra "conta em exclusão" com opção de cancelar, se a política de produto quiser oferecer isso.
- `GET /v2/me/export` gera um ZIP com os dados pessoais e metadados de projetos (SPEC-19 LCH-03).

### AUTH-16: Emails transacionais

- Porta `Mailer.send(template, to, data)` com adaptadores `ConsoleMailer` (dev e teste: grava em arquivo temporário ou em log) e `ResendMailer` ou `SesMailer` (prod, ver SPEC-18).
- Templates em pt-BR: verificação, recuperação, aviso de cadastro duplicado, conta vinculada ao Google, senha alterada e exclusão agendada.
- O envio é assíncrono (tabela `outbox` processada pelo worker). Uma falha no provedor não bloqueia a request.

### AUTH-17: Modo local e migração

- `AUTH_MODE=local`: injeta um usuário fixo `dev@localhost` e ignora cookies. Serve para `npm run dev` e para o CLI. **Proibido** com `ENV=prod`; o startup falha.
- `AUTH_MODE=accounts`: é o comportamento desta spec.
- As rotas `/v1/auth/*`, `/v1/workspaces` e `VECTORIZATION_ACCESS_KEY` são removidas quando o front migrar para `/v2` (SPEC-14 BE-08).

## 5. Configuração

| Variável | Exemplo | Notas |
|---|---|---|
| `AUTH_MODE` | `accounts` | `local` só fora de prod |
| `AUTH_ISSUER` | `https://api.vetoriza.app` | |
| `AUTH_JWT_KEYS` | `[{"kid":"2026-12","secret":"…"}]` | Segredo; rotação semestral |
| `AUTH_TOKEN_PEPPER`, `AUTH_CSRF_KEY`, `AUTH_COOKIE_KEY` | 32 bytes em base64 | Segredos distintos |
| `APP_ORIGINS` | `https://vetoriza.app` | Lista |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | | Um par por ambiente |
| `SIGNUP_MODE` | `open` / `invite` / `closed` | |
| `MAIL_PROVIDER`, `MAIL_FROM` | `resend`, `Vetoriza <no-reply@…>` | |

## 6. Testes de aceitação

- **Contrato:** cada endpoint em `/v2/auth/*` tem testes de sucesso e de erro e aparece no OpenAPI.
- **Segurança:**
  - JWT com `alg=none`, `alg=RS256` ou `kid` desconhecido é rejeitado.
  - Token expirado → `TOKEN_EXPIRED`.
  - Um refresh reutilizado fora da graça revoga a família; dentro da graça (duas abas), não revoga.
  - Uma rota mutável sem `Origin` ou sem `X-CSRF-Token` responde `403`.
  - Login com email inexistente e com senha errada dá a mesma resposta, e o tempo médio difere em menos de 50 ms.
  - Os cookies têm exatamente os atributos da seção 3.
- **OIDC:** um Google simulado (servidor fake com JWKS próprio) cobre `state` inválido, `nonce` divergente, `email_verified=false` e as quatro linhas de vínculo da AUTH-10.
- **Rate limiting:** a 21ª tentativa por IP em 10 min responde `429` com `Retry-After`.
- **Isolamento:** o usuário B recebe 404 em todos os recursos do usuário A (reaproveitando os cenários atuais de workspace).
- **Playwright** (`frontend/tests/auth.spec.ts`): cadastro → email capturado pelo `ConsoleMailer` → verificação → logout → login → JWT expirado (com relógio controlado no back-end de teste) → refresh transparente → logout em todos os dispositivos.
- **Limpeza:** os testes usam banco e diretório temporários, conforme o `AGENTS.md`.

## 7. Deixado para quem implementar

- Escolher entre `authlib` e uma implementação direta com `httpx` + `PyJWT`.
- Formato exato dos templates de email.
- Calibrar os parâmetros do Argon2id no host final, mantendo o alvo de cerca de 250 ms.
