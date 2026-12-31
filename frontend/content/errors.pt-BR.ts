import type { components } from "../lib/api/openapi";

export type OpenApiErrorCode = components["schemas"]["ErrorCode"];

export type ApiErrorCode =
  | OpenApiErrorCode
  // Extra domain & client fallbacks
  | "TOKEN_USED"
  | "TOKEN_EXPIRED_LINK"
  | "OAUTH_EMAIL_UNVERIFIED"
  | "PASSWORD_REQUIRED"
  | "ACCOUNT_DISABLED"
  | "ACCOUNT_PENDING_DELETION"
  | "EXPORT_FAILED"
  | "EXPORT_IN_PROGRESS"
  | "CAPACITY"
  | "JOB_NOT_CANCELLABLE"
  | "DETECTION_AMBIGUOUS"
  | "EXTRACTION_FAILED"
  | "QUALITY_GATE_FAILED"
  | "INVALID_ACCESS_KEY"
  | "UNAUTHORIZED"
  | "LOGIN_REQUIRED"
  | "REQUEST_FAILED"
  | "NETWORK_ERROR";

export const ERROR_MESSAGES: Record<ApiErrorCode, string> = {
  // SPEC-13
  AUTH_REQUIRED: "Entre na sua conta para continuar.",
  TOKEN_EXPIRED: "Sua sessão foi renovada automaticamente. Tente novamente.",
  SESSION_REVOKED: "Sua sessão foi encerrada. Entre novamente para continuar.",
  INVALID_CREDENTIALS: "Email ou senha incorretos.",
  EMAIL_TAKEN: "Já existe uma conta com este email. Entre ou recupere a senha.",
  EMAIL_NOT_VERIFIED: "Confirme seu email para liberar exportações para impressão.",
  INVALID_TOKEN: "Este link é inválido ou já expirou. Solicite um novo.",
  TOKEN_USED: "Este link já foi utilizado. Solicite um novo se precisar.",
  TOKEN_EXPIRED_LINK: "Este link expirou. Solicite um novo para continuar.",
  OAUTH_ERROR: "Não foi possível entrar com o Google. Tente novamente ou use seu email e senha.",
  OAUTH_UNAVAILABLE: "O login com Google não está disponível no momento. Entre com email e senha.",
  OAUTH_EMAIL_UNVERIFIED: "O email da sua conta Google precisa estar verificado para entrar.",
  PASSWORD_REQUIRED: "Confirme sua senha atual para concluir esta alteração.",
  OAUTH_UNLINK_FORBIDDEN: "Defina uma senha na sua conta antes de desvincular o Google.",
  INVITE_REQUIRED: "O cadastro está disponível apenas com código de convite.",
  SIGNUP_CLOSED: "Novos cadastros estão temporariamente fechados.",
  DISPOSABLE_EMAIL: "Use um endereço de email permanente para criar sua conta.",
  ACCOUNT_DISABLED: "Esta conta está desativada. Entre em contato com o suporte.",
  ACCOUNT_PENDING_DELETION: "Esta conta está com exclusão agendada.",
  WEAK_PASSWORD: "Escolha uma senha mais forte, com pelo menos 10 caracteres.",

  // SPEC-14
  INTERNAL_ERROR: "Ocorreu um erro inesperado no servidor. Tente novamente em instantes.",
  ORIGIN_REJECTED: "Origem da solicitação não autorizada.",
  CSRF_REJECTED: "Sua verificação de segurança expirou. Recarregue a página e tente novamente.",
  QUOTA_EXCEEDED: "Você atingiu o limite do seu plano para este período.",
  RATE_LIMITED: "Muitas tentativas em sequência. Aguarde alguns instantes e tente novamente.",
  NOT_FOUND: "O item solicitado não foi encontrado.",
  INVALID_REQUEST: "Confira os dados informados e tente novamente.",
  MEDIA_TYPE: "Tipo de arquivo ou conteúdo não aceito por esta operação.",
  TIMEOUT: "A operação demorou mais do que o esperado. Tente novamente.",

  // SPEC-15
  REVISION_CONFLICT: "A seleção mudou em outra aba. Recarregue antes de salvar novos ajustes.",
  INVALID_SELECTION: "A seleção não corresponde às regiões detectadas no documento.",
  LIMIT_EXCEEDED: "O arquivo ou a operação excede o limite permitido pelo plano.",
  UNSUPPORTED_FEATURE: "O arquivo contém um formato ou recurso incompatível.",
  INVALID_INPUT: "O arquivo enviado está corrompido ou não é compatível.",
  UPLOAD_INCOMPLETE: "O envio do arquivo não foi concluído. Tente enviar novamente.",
  UPLOAD_HASH_MISMATCH: "O arquivo enviado chegou incompleto. Tente enviar novamente.",
  DOCUMENT_ARCHIVED: "O arquivo original expirou e foi arquivado. Envie o arquivo novamente para reprocessar.",
  STORAGE_QUOTA_EXCEEDED: "Seu espaço de armazenamento de logos está cheio.",

  // SPEC-16
  QUEUE_FULL: "Você já tem muitos processamentos na fila. Aguarde um deles terminar.",
  INVALID_IDEMPOTENCY_KEY: "Identificador de requisição inválido. Tente novamente.",
  IDEMPOTENCY_CONFLICT: "Esta operação já foi enviada com outros parâmetros.",
  WORKER_LOST: "O processamento foi interrompido por uma falha temporária. Tente novamente.",
  EXPORT_FAILED: "Não foi possível gerar o arquivo de exportação. Tente novamente.",
  EXPORT_EXPIRED: "O arquivo desta exportação expirou. Exporte novamente.",
  EXPORT_IN_PROGRESS: "A exportação ainda está em andamento. Aguarde alguns instantes.",
  PRINT_FAILED: "Não foi possível gerar o arquivo para impressão.",
  OUTLINE_FAILED: "Não foi possível preparar o contorno. Tente novamente ou selecione Sem contorno.",
  CAPACITY: "O servidor está ocupado no momento. Aguarde alguns segundos e tente novamente.",
  JOB_NOT_CANCELLABLE: "Este processamento já foi encerrado e não pode ser cancelado.",

  // Core Engine
  DETECTION_AMBIGUOUS: "Os limites do logo precisam de revisão manual.",
  EXTRACTION_FAILED: "Não foi possível extrair o logo desta região.",
  QUALITY_GATE_FAILED: "O vetor gerado não atingiu o padrão mínimo de fidelidade.",

  // Fallbacks
  INVALID_ACCESS_KEY: "Chave de acesso inválida. Confira a chave e tente novamente.",
  UNAUTHORIZED: "Sua sessão expirou. Entre novamente para continuar.",
  LOGIN_REQUIRED: "Entre na sua conta para continuar.",
  REQUEST_FAILED: "Não foi possível concluir a operação.",
  NETWORK_ERROR: "Não foi possível comunicar com o servidor. Verifique sua conexão.",
};

export function isApiErrorCode(code: string): code is ApiErrorCode {
  return Object.prototype.hasOwnProperty.call(ERROR_MESSAGES, code);
}

export function getErrorMessage(code?: string | null, fallback?: string): string {
  if (code && isApiErrorCode(code)) {
    return ERROR_MESSAGES[code];
  }
  return fallback ?? ERROR_MESSAGES.REQUEST_FAILED;
}

export function formatQuotaExceededMessage(details?: {
  limit?: number;
  used?: number;
  resets_at?: string;
}): string {
  if (!details?.resets_at) return ERROR_MESSAGES.QUOTA_EXCEEDED;
  const formattedDate = new Intl.DateTimeFormat("pt-BR", {
    day: "numeric",
    month: "short",
  }).format(new Date(details.resets_at));
  return `Limite do mês atingido (${details.used ?? details.limit ?? ""}/${details.limit ?? ""}). Renova em ${formattedDate}.`;
}
