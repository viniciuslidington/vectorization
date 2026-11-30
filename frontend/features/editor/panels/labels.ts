import type { Background, Result } from "../../../lib/api";

export const backgroundOptions = [
  ["preserve", "Manter fundo"],
  ["transparent", "Solicitar transparência"],
  ["needs_review", "Revisar fundo"],
] satisfies [Background, string][];

const states: Record<string, string> = {
  detected: "Detectada", needs_review: "Em revisão", approved: "Aprovado",
  failed: "Falhou", queued: "Na fila", running: "Processando", completed: "Concluído",
  partial: "Resultado parcial", cancelled: "Cancelado", not_processed: "Pendente",
};
export const statusText = (status: string) => states[status] ?? status;
const strategies: Record<string, string> = {
  native_extraction: "Vetor nativo", raster_tracing: "Traçado raster", hybrid: "Composição híbrida", needs_review: "Estratégia em revisão",
};
export const routeText = (route?: string) => route ? strategies[route] ?? route : "Estratégia em revisão";
export function resultIssue(result: Result) {
  return result.outcome.issues[0] ?? result.outcome.report?.critical_failures[0] ?? result.outcome.report?.issues[0];
}

export function issueText(issue: { code: string; message: string }) {
  if (issue.code === "DETECTION_AMBIGUOUS") return "Os limites do logo precisam de revisão.";
  if (issue.code === "QUALITY_GATE_FAILED") return "O SVG gerado não atingiu os critérios de qualidade.";
  return issue.message;
}
