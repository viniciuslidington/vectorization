import type { Background } from "../../../lib/api";

export const backgroundOptions = [
  ["preserve", "Manter fundo"],
  ["transparent", "Solicitar transparência"],
  ["needs_review", "Revisar fundo"],
] satisfies [Background, string][];

const states: Record<string, string> = {
  detected: "Detectada",
  needs_review: "Em revisão",
  approved: "Aprovado",
  failed: "Falhou",
  queued: "Na fila",
  running: "Processando",
  completed: "Concluído",
  partial: "Resultado parcial",
  cancelled: "Cancelado",
  not_processed: "Pendente",
};
export const statusText = (status: string) => states[status] ?? status;

const strategies: Record<string, string> = {
  native_extraction: "Vetor nativo",
  raster_tracing: "Traçado raster",
  hybrid: "Composição híbrida",
  needs_review: "Estratégia em revisão",
};
export const routeText = (route?: string) => (route ? strategies[route] ?? route : "Estratégia em revisão");
