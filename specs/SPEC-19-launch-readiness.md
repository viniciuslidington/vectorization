# SPEC-19: Prontidão para lançamento (licenças, privacidade, abuso, operação)

Status: proposta · Eixo G · **Adiada** junto com o lançamento (ver roadmap), exceto LCH-03 e LCH-04 básico · Complementa [SPEC-11](SPEC-11-security.md)

## 1. Objetivo

Reunir os requisitos **não funcionais** que precisam estar atendidos para abrir o produto ao público. A matriz da seção 4 é o gate do lançamento.

## 2. Requisitos

### LCH-01: Licença do PyMuPDF/MuPDF (bloqueador do lançamento)

- O PyMuPDF 1.28 e o MuPDF são distribuídos sob **AGPL-3.0 ou licença comercial da Artifex** (inventário no [ADR-006](../docs/adr/ADR-006-local-worker-security.md#dependency-and-artifact-terms)).
- A seção 13 da AGPL exige que usuários que interagem com o programa **pela rede** possam obter o código-fonte correspondente. Um produto web proprietário que usa o PyMuPDF sem licença comercial está nessa situação.
- Opções:

| Opção | Implica |
|---|---|
| A. Licença comercial da Artifex | Custo anual, mas o código permanece proprietário |
| B. Publicar o produto sob AGPL-3.0 | Repositório público (ou fonte oferecida a cada usuário), com aviso e link no app; concorrentes podem reutilizar |
| C. Substituir o PyMuPDF | `pypdfium2` (BSD/Apache) cobre o render, mas a extração nativa de desenhos (M04, `get_drawings`) não tem equivalente direto. Seria um projeto de pesquisa, inviável antes do lançamento |

- **Decisão registrada num ADR antes de qualquer acesso público, incluindo o beta aberto.** Um beta fechado com convidados também é "interação pela rede", e a recomendação é resolver antes de qualquer convite.
- Os demais componentes (VTracer MIT, Typst Apache-2.0, resvg MIT/Apache, Pillow MIT-CMU, MUI/Next MIT, Geist OFL) exigem apenas a preservação de avisos. Uma página `/licencas` no front lista as atribuições.

### LCH-02: Documentos legais

- **Termos de uso**: uso aceitável (não enviar conteúdo de terceiros sem direito), responsabilidade sobre a marca vetorizada, limites do plano gratuito e suspensão por abuso.
- **Política de privacidade (LGPD)**: dados coletados (email, nome, IP truncado, arquivos), finalidade, base legal (execução de contrato), retenção (SPEC-15 LIB-07), operadores (provedores de hospedagem, banco, storage e email), transferência internacional (quando os provedores processarem fora do Brasil), direitos do titular e contato do encarregado.
- **Cookies**: apenas cookies estritamente necessários (sessão, CSRF e OAuth), que dispensam banner de consentimento. Se algum dia entrar analytics com cookie, é preciso de consentimento. A preferência é por analytics sem cookies.
- Aceite dos termos registrado no cadastro (`users.terms_version`, `accepted_at`).

### LCH-03: Direitos do titular

- **Acesso e portabilidade**: `GET /v2/me/export` gera um ZIP com o perfil, os projetos (metadados), os assets SVG e o histórico de uso, entregue por URL assinada, com limite de 1 por dia.
- **Exclusão**: SPEC-13 AUTH-15 e SPEC-15 LIB-08, concluída em até 30 dias.
- **Correção**: edição de nome e email (a troca de email exige verificação do novo endereço).

### LCH-04: Abuso e limites

- O rate limiting da SPEC-13 AUTH-13 é estendido a: upload (10 por hora por usuário no plano free), criação de jobs (cotas via SPEC-15) e exports.
- **CAPTCHA** (Cloudflare Turnstile, que é focado em privacidade) no cadastro com email, **ativado por flag** quando as métricas mostrarem cadastro automatizado. Não fica ligado por padrão.
- Bloqueio de domínios de email descartáveis (lista atualizável) com `SIGNUP_BLOCK_DISPOSABLE=true`.
- Ação administrativa mínima: um script de CLI `logo-vectorize-admin disable-user <email>` que desativa a conta e revoga as sessões, até existir um painel.
- Os limites de entrada do SPEC-11 (25 MiB, 20 páginas, 25 MP e timeouts) continuam valendo e são lidos de `Limits`.

### LCH-05: Observabilidade

- **Logs** JSON estruturados com `request_id`, `user_id` **pseudonimizado** (HMAC), rota, status, latência e `job_id`. **Proibido** registrar email, nome de arquivo, conteúdo, tokens, cookies ou cabeçalho `Authorization`. Teste automatizado: um log capturado durante o e2e não pode conter o email nem o nome de arquivo de teste.
- **Métricas**: RED da API por rota (taxa, erros e duração), as métricas de fila da SPEC-16 PROC-08, pool de banco, latência do storage, falhas do sandbox e emails enviados ou falhos.
- **Erros**: Sentry (ou equivalente) no back-end e no front-end, com scrubbing de PII e sem enviar corpo de request.
- **Tracing** (OpenTelemetry) para request → fila → worker → estágios, com amostragem de 10%.
- **SLOs iniciais**:
  - disponibilidade da API de 99,5% por mês;
  - p95 de `GET` da API < 300 ms;
  - p95 de espera na fila < 60 s em horário comercial;
  - taxa de jobs com `failed` por infraestrutura < 1%.
- **Alertas**: SLO queimando 2× mais rápido que o previsto, fila > 50 por mais de 10 min, worker sem heartbeat, erro 5xx > 2% em 5 min, falha no `check_worker_sandbox` em deploy e backup não concluído.

### LCH-06: Revisão de segurança

Checklist antes do lançamento, com evidência anexada no PR de lançamento:

- [ ] Ameaças modeladas (STRIDE) para identidade, upload, processamento e download.
- [ ] Testes da SPEC-13 §6 verdes em staging.
- [ ] Matriz de autorização (SPEC-15 LIB-06) verde em staging.
- [ ] Cabeçalhos: CSP, HSTS, `X-Content-Type-Options`, `Referrer-Policy: strict-origin-when-cross-origin` e `Permissions-Policy`.
- [ ] SVG servido apenas como download ou via `<img>`; nunca embutido inline no DOM (o pipeline já valida o subconjunto, conforme o SEC-02).
- [ ] URLs assinadas com TTL ≤ 60 s e escopo de um objeto.
- [ ] Sandbox verificado no host de produção (INF-01) e teste de regressão do sandbox no CI Linux.
- [ ] Varredura DAST (OWASP ZAP baseline) em staging sem achados altos.
- [ ] Dependências sem vulnerabilidades altas conhecidas (`pip-audit`, `npm audit` e Trivy).
- [ ] Rotação de segredos testada (troca de `kid` JWT sem derrubar sessões).
- [ ] Pentest externo: **recomendado** antes de lançar planos pagos e opcional no beta.

### LCH-07: Lançamento em etapas

1. **Beta fechado** (`SIGNUP_MODE=invite`): de 20 a 50 convidados, com coleta de feedback e acompanhamento dos SLOs e do custo por job.
2. **Beta aberto** (`SIGNUP_MODE=open`), com limites conservadores.
3. **Lançamento público**: landing indexável, comunicação e, depois, a spec de cobrança.

Os critérios para avançar de etapa são: duas semanas sem incidentes de severidade alta, SLOs dentro da meta e custo por usuário ativo dentro do orçamento.

### LCH-08: Suporte e operação

- Um email de suporte e uma página de status simples (pode ser o Better Stack free).
- Um runbook em `docs/operations/` cobrindo: fila parada, worker sem sandbox, banco cheio, storage indisponível, rotação de segredos e restauração de backup.

## 3. Fora de escopo

- Certificações formais (SOC 2, ISO 27001).
- Painel administrativo completo.

## 4. Matriz de lançamento (gate da pendência de lançamento)

| ID | Item | Responsável | Status |
|---|---|---|---|
| LCH-01 | Licença do PyMuPDF decidida e executada | Produto + jurídico | pendente |
| LCH-02 | Termos, privacidade e aceite no cadastro | Produto + jurídico | pendente |
| LCH-03 | Exportação e exclusão de dados | Back-end | pendente |
| LCH-04 | Rate limiting e anti-abuso | Back-end | pendente |
| LCH-05 | Logs, métricas, erros, SLOs e alertas | Infra | pendente |
| LCH-06 | Checklist de segurança | Back-end + infra | pendente |
| LCH-07 | Plano de etapas e flags | Produto | pendente |
| LCH-08 | Suporte e runbooks | Infra | pendente |
| INF-01..08 | Infra (SPEC-18) | Infra | pendente |
