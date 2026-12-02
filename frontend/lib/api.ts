export type Box = [number, number, number, number];
export type Background = "preserve" | "transparent" | "needs_review";
export type OutlineStyle = "none" | "white" | "black";
export type Region = {
  id: string;
  page_index: number;
  bbox: Box;
  origin_ids: string[];
  enabled: boolean;
  background: Background;
  confirmed?: boolean;
};
export type Selection = { revision: number; actor: string | null; regions: Region[] };
export type PageView = {
  index: number;
  width: number;
  height: number;
  preview_url: string | null;
  strategies: { origin_id: string; route: string }[];
  detection: { instances: { id: string; bbox: Box; status: string; method?: { name: string } }[] };
};
export type DocumentView = {
  id: string;
  source_format: string;
  pages: PageView[];
  candidate_count: number;
  selection: Selection;
};
export type JobStatus = "queued" | "running" | "completed" | "partial" | "failed" | "cancelled";
type Issue = { code: string; message: string };
export type Result = {
  region_id: string;
  asset_url: string | null;
  outcome: {
    status: string;
    asset: { strategy: string; view_box: Box; provenance: { key: string; value: unknown }[] } | null;
    issues: Issue[];
    report: {
      status: string;
      issues: Issue[];
      critical_failures: Issue[];
      metrics: { name: string; value: number | null; limit: { bound: number } | null }[];
    } | null;
  };
};
export type Job = {
  id: string;
  document_id: string;
  selection_revision: number;
  status: JobStatus;
  total: number;
  finished: number;
  regions: Result[];
  bundle_url: string | null;
  pdf_url: string | null;
  issue: Issue | null;
};
export type PrintLayout = {
  width_mm: number;
  height_mm: number;
  margin_mm: number;
  format: "pdf" | "png" | "svg";
  dpi: 150 | 300 | 600;
  outline?: OutlineStyle;
};

export const outlineSuffix: Record<OutlineStyle, string> = {
  none: "",
  white: "-contorno-branco",
  black: "-contorno-preto",
};

export function outlinedAsset(path: string, outline: OutlineStyle) {
  return outline === "none" ? path : `${path}?outline=${outline}`;
}

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
  }
}

export function requestErrorMessage(cause: unknown) {
  return cause instanceof ApiError
    ? cause.message
    : "Não foi possível comunicar com o servidor.";
}

export const loginRequiredEvent = "vectorization:login-required";

export async function request(path: string, token?: string, options: RequestInit = {}): Promise<Response> {
  const endpoint = new URL(path, window.location.origin);
  if (endpoint.origin !== window.location.origin || !endpoint.pathname.startsWith("/v1/")) {
    throw new Error("Endereço de operação inválido.");
  }
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(endpoint, { ...options, headers, cache: "no-store", redirect: "error" });
  if (response.ok) return response;
  const payload = await response.json().catch(() => null);
  const code = payload?.error?.code ?? "REQUEST_FAILED";
  if (response.status === 401 && code === "LOGIN_REQUIRED") {
    window.dispatchEvent(new Event(loginRequiredEvent));
  }
  const messages: Record<string, string> = {
    INVALID_ACCESS_KEY: "Chave de acesso inválida. Confira a chave e tente novamente.",
    UNAUTHORIZED: "A sessão da área de trabalho expirou. Envie o arquivo novamente.",
    REVISION_CONFLICT: "A seleção mudou. Reabra o documento antes de enviar outros ajustes.",
    LIMIT_EXCEEDED: "O arquivo ou a operação excedeu o limite do servidor.",
    UNSUPPORTED_FEATURE: "O arquivo contém um formato ou recurso incompatível.",
    INVALID_INPUT: "O arquivo enviado é inválido.",
    INVALID_REQUEST: "Confira os valores informados e tente novamente.",
    INVALID_SELECTION: "A seleção não corresponde às regiões detectadas.",
    CAPACITY: "O servidor está ocupado. Aguarde ou remova um resultado anterior.",
    OUTLINE_FAILED: "Não foi possível preparar o contorno. Tente novamente ou selecione Sem contorno.",
    PRINT_FAILED: "Não foi possível gerar o arquivo para impressão.",
  };
  throw new ApiError(response.status, code, messages[code] ?? "Não foi possível concluir a operação.");
}

export async function json<T>(path: string, token?: string, options?: RequestInit): Promise<T> {
  return (await request(path, token, options)).json() as Promise<T>;
}

export function body(data: unknown, method: "POST" | "PUT"): RequestInit {
  return { method, body: JSON.stringify(data), headers: { "Content-Type": "application/json" } };
}

export function isActive(status?: JobStatus) {
  return status === "queued" || status === "running";
}

export const vercelEnvironment = process.env.NEXT_PUBLIC_VECTORIZATION_ENV;

export async function uploadDocument(file: File, token: string): Promise<DocumentView> {
  const partBytes = 4 * 1024 * 1024;
  const headers = { "Content-Type": "application/octet-stream" };
  if (!vercelEnvironment || file.size <= partBytes) {
    return json<DocumentView>("/v1/documents", token, { method: "POST", headers, body: file });
  }
  if (file.size > 25 * 1024 * 1024) {
    throw new ApiError(413, "LIMIT_EXCEEDED", "Escolha um arquivo de até 25 MiB.");
  }
  const { id } = await json<{ id: string }>("/v1/uploads", token, { method: "POST" });
  const path = `/v1/uploads/${id}`;
  const parts = Math.ceil(file.size / partBytes);
  try {
    for (let index = 0; index < parts; index++) {
      await request(`${path}/parts/${index}`, token, {
        method: "PUT", headers, body: file.slice(index * partBytes, (index + 1) * partBytes),
      });
    }
    return await json<DocumentView>(`${path}/complete?parts=${parts}`, token, { method: "POST" });
  } catch (error) {
    await request(path, token, { method: "DELETE" }).catch(() => {});
    throw error;
  }
}
