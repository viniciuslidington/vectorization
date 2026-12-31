import createClient from "openapi-fetch";
import { formatQuotaExceededMessage, getErrorMessage } from "../../content/errors.pt-BR";
import { buildLoginRedirectUrl } from "./redirect";
import type { ApiErrorDetails, ApiErrorEnvelope, ApiErrorIssue, SessionResponse, paths } from "./types";

const AUTH_CHANNEL_NAME = "vetoriza:auth";
const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const ENVELOPE_KEYS = new Set(["code", "message", "issue", "request_id", "details"]);

export class V2ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details?: ApiErrorDetails,
    readonly issue?: ApiErrorIssue | null,
    readonly requestId?: string,
  ) {
    super(message);
    this.name = "V2ApiError";
  }
}

export function apiBaseUrl(): string {
  return process.env.NEXT_PUBLIC_API_URL ?? "";
}

export function createIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

// Strictly in-memory CSRF token per SPEC-13 AUTH-11 (never persisted to storage).
let csrfTokenMemory: string | null = null;

export function getCsrfToken(): string | null {
  return csrfTokenMemory;
}

export function setCsrfToken(token: string | null): void {
  csrfTokenMemory = token;
}

export function clearCsrfToken(): void {
  csrfTokenMemory = null;
}

type AuthSyncListener = (event: { type: "refreshed" | "logged_out" }) => void;
const authListeners = new Set<AuthSyncListener>();
let authChannel: BroadcastChannel | null = null;

function ensureAuthChannel(): BroadcastChannel | null {
  if (typeof window === "undefined" || typeof BroadcastChannel === "undefined") return null;
  if (!authChannel) {
    authChannel = new BroadcastChannel(AUTH_CHANNEL_NAME);
    authChannel.onmessage = (event: MessageEvent<{ type?: "refreshed" | "logged_out" }>) => {
      const type = event.data?.type;
      if (type !== "refreshed" && type !== "logged_out") return;
      if (type === "logged_out") clearCsrfToken();
      for (const listener of authListeners) listener({ type });
    };
  }
  return authChannel;
}

export function subscribeAuthSync(listener: AuthSyncListener): () => void {
  ensureAuthChannel();
  authListeners.add(listener);
  return () => {
    authListeners.delete(listener);
  };
}

export function broadcastAuthSync(type: "refreshed" | "logged_out"): void {
  ensureAuthChannel()?.postMessage({ type });
}

let onAuthLostHandler: ((redirectUrl: string) => void) | null = null;

export function registerAuthLostHandler(handler: ((redirectUrl: string) => void) | null): void {
  onAuthLostHandler = handler;
}

function isProtectedAppRoute(pathname: string): boolean {
  return (pathname === "/app" || pathname.startsWith("/app/")) && !pathname.startsWith("/app/dev");
}

function handleAuthLost(): void {
  clearCsrfToken();
  broadcastAuthSync("logged_out");
  if (typeof window === "undefined") return;
  const { pathname, search } = window.location;
  if (!isProtectedAppRoute(pathname)) return;
  const redirectUrl = buildLoginRedirectUrl(`${pathname}${search}`);
  if (onAuthLostHandler) {
    onAuthLostHandler(redirectUrl);
  } else {
    window.location.replace(redirectUrl);
  }
}

let inFlightRefresh: Promise<boolean> | null = null;

export async function refreshSessionSingleFlight(): Promise<boolean> {
  if (inFlightRefresh) return inFlightRefresh;

  inFlightRefresh = (async () => {
    try {
      const response = await globalThis.fetch(`${apiBaseUrl()}/v2/auth/refresh`, {
        method: "POST",
        credentials: "include",
        cache: "no-store",
      });
      if (!response.ok) return false;

      if (!csrfTokenMemory) {
        const sessionRes = await globalThis.fetch(`${apiBaseUrl()}/v2/auth/session`, {
          method: "GET",
          credentials: "include",
          cache: "no-store",
        });
        if (sessionRes.ok) {
          const data = (await sessionRes.json().catch(() => null)) as SessionResponse | null;
          setCsrfToken(data?.authenticated && data.csrf_token ? data.csrf_token : null);
        }
      }

      broadcastAuthSync("refreshed");
      return true;
    } catch {
      return false;
    } finally {
      inFlightRefresh = null;
    }
  })();

  return inFlightRefresh;
}

function attachCsrf(request: Request): Request {
  if (!MUTATING_METHODS.has(request.method.toUpperCase())) return request;
  if (!csrfTokenMemory || request.headers.has("X-CSRF-Token")) return request;
  const headers = new Headers(request.headers);
  headers.set("X-CSRF-Token", csrfTokenMemory);
  return new Request(request, { headers });
}

async function apiFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const baseRequest = input instanceof Request ? input : new Request(input, init);
  const firstRequest = attachCsrf(baseRequest);
  const retrySnapshot = firstRequest.clone();
  const pathname = new URL(firstRequest.url, "https://vetoriza.local").pathname;

  const response = await globalThis.fetch(firstRequest);
  if (response.ok) return response;

  const payload = (await response.clone().json().catch(() => null)) as ApiErrorEnvelope | null;
  const code = payload?.error?.code;

  // The browser drops the access cookie when it expires, so the API then answers
  // AUTH_REQUIRED instead of TOKEN_EXPIRED while the refresh cookie is still valid.
  if (
    response.status === 401 &&
    (code === "TOKEN_EXPIRED" || code === "AUTH_REQUIRED") &&
    !pathname.endsWith("/v2/auth/refresh")
  ) {
    const refreshed = await refreshSessionSingleFlight();
    if (refreshed) {
      const retriedRequest = attachCsrf(retrySnapshot);
      const retried = await globalThis.fetch(retriedRequest);
      if (retried.ok) return retried;
      const retryPayload = (await retried.clone().json().catch(() => null)) as ApiErrorEnvelope | null;
      const retryCode = retryPayload?.error?.code;
      if (retried.status === 401 && (retryCode === "AUTH_REQUIRED" || retryCode === "SESSION_REVOKED")) {
        handleAuthLost();
      }
      return retried;
    }
    handleAuthLost();
    return response;
  }

  if (response.status === 401 && code === "SESSION_REVOKED") {
    handleAuthLost();
  }

  return response;
}

export const apiClient = createClient<paths>({
  baseUrl: apiBaseUrl(),
  credentials: "include",
  fetch: apiFetch,
});

function extractErrorDetails(
  errorObj: Partial<ApiErrorEnvelope["error"]> | undefined,
  response?: Response,
): ApiErrorDetails | undefined {
  const merged: ApiErrorDetails = {};
  if (errorObj && typeof errorObj === "object") {
    if (errorObj.details && typeof errorObj.details === "object") {
      Object.assign(merged, errorObj.details);
    }
    for (const [key, value] of Object.entries(errorObj)) {
      if (!ENVELOPE_KEYS.has(key) && value !== undefined) {
        merged[key] = value;
      }
    }
  }
  if (merged.retry_after === undefined && response) {
    const retryAfter = response.headers.get("Retry-After");
    if (retryAfter) {
      const parsed = Number(retryAfter);
      if (Number.isFinite(parsed) && parsed > 0) {
        merged.retry_after = parsed;
      }
    }
  }
  return Object.keys(merged).length > 0 ? merged : undefined;
}

export function toV2ApiError(status: number, rawError: unknown, response?: Response): V2ApiError {
  const envelope = rawError as Partial<ApiErrorEnvelope> | null | undefined;
  const errorObj = envelope?.error;
  const code = errorObj?.code ?? (status === 0 ? "NETWORK_ERROR" : "REQUEST_FAILED");
  const details = extractErrorDetails(errorObj, response);
  const message =
    code === "QUOTA_EXCEEDED"
      ? formatQuotaExceededMessage(details)
      : getErrorMessage(code, errorObj?.message);
  return new V2ApiError(status, code, message, details, errorObj?.issue, errorObj?.request_id);
}

export function unwrapApiResult<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (!result.response.ok) {
    throw toV2ApiError(result.response.status, result.error, result.response);
  }
  return result.data as T;
}

export function googleOAuthStartUrl(returnTo = "/app"): string {
  const base = apiBaseUrl();
  const params = new URLSearchParams({ return_to: returnTo });
  return `${base}/v2/auth/oauth/google/start?${params.toString()}`;
}
