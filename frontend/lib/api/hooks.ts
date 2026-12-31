"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiBaseUrl, apiClient, createIdempotencyKey, getCsrfToken, toV2ApiError, unwrapApiResult } from "./client";
import { sessionQueryKey, useSession } from "./session";
import type {
  AssetDetail,
  AssetSummary,
  AssetUpdateRequest,
  ChangePasswordRequest,
  DeleteAccountRequest,
  DeviceSessionListView,
  DocumentDetailView,
  ExportRecord,
  ExportRequest,
  JobCreateRequest,
  JobDetailView,
  MeView,
  OkMessageView,
  Paginated,
  ProjectCreateRequest,
  ProjectDetail,
  ProjectSummary,
  ProjectUpdateRequest,
  SelectionHistoryView,
  SelectionV2,
  SelectionWriteV2,
  UpdateMeRequest,
  UsageSummary,
} from "./types";

export { useSession };

const DIRECT_UPLOAD_LIMIT_BYTES = 4 * 1024 * 1024;

/**
 * Backoff polling schedule per SPEC-16 PROC-06:
 * 1s during the first 10s, 2s up to 30s, then 5s.
 */
export function getJobPollIntervalMs(elapsedMs: number): number {
  if (elapsedMs < 10_000) return 1_000;
  if (elapsedMs < 30_000) return 2_000;
  return 5_000;
}

const jobEtagCache = new Map<string, { etag: string; data: JobDetailView }>();
const jobPollStartCache = new Map<string, number>();

async function sha256Hex(buffer: ArrayBuffer): Promise<string> {
  const hashBuffer = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(hashBuffer))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export function useProjects(params?: { q?: string; cursor?: string; limit?: number; enabled?: boolean }) {
  return useQuery<Paginated<ProjectSummary>>({
    queryKey: ["v2", "projects", params?.q ?? "", params?.cursor ?? "", params?.limit ?? 24],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/projects", {
        params: { query: { q: params?.q || undefined, cursor: params?.cursor, limit: params?.limit } },
      });
      return unwrapApiResult(result);
    },
    enabled: params?.enabled ?? true,
  });
}

export function useProjectPages(params: { q?: string; limit: number }) {
  return useInfiniteQuery({
    queryKey: ["v2", "projects", "pages", params],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }): Promise<Paginated<ProjectSummary>> => {
      const result = await apiClient.GET("/v2/projects", {
        params: { query: { ...params, cursor: pageParam } },
      });
      return unwrapApiResult(result);
    },
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
}

export function useProject(id: string | null, options?: { enabled?: boolean }) {
  return useQuery<ProjectDetail>({
    queryKey: ["v2", "project", id],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/projects/{project_id}", {
        params: { path: { project_id: id! } },
      });
      return unwrapApiResult(result);
    },
    enabled: Boolean(id) && (options?.enabled ?? true),
  });
}

export function useCreateProject() {
  const queryClient = useQueryClient();
  return useMutation<ProjectSummary, Error, ProjectCreateRequest>({
    mutationFn: async (body) => {
      const result = await apiClient.POST("/v2/projects", { body });
      return unwrapApiResult(result);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["v2", "projects"] });
    },
  });
}

export function useRenameProject() {
  const queryClient = useQueryClient();
  return useMutation<ProjectSummary, Error, { projectId: string; body: ProjectUpdateRequest }>({
    mutationFn: async ({ projectId, body }) => {
      const result = await apiClient.PATCH("/v2/projects/{project_id}", {
        params: { path: { project_id: projectId } },
        body,
      });
      return unwrapApiResult(result);
    },
    onSuccess: (updated) => {
      void queryClient.invalidateQueries({ queryKey: ["v2", "projects"] });
      void queryClient.invalidateQueries({ queryKey: ["v2", "project", updated.id] });
    },
  });
}

export function useDeleteProject() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: async (projectId) => {
      const result = await apiClient.DELETE("/v2/projects/{project_id}", {
        params: { path: { project_id: projectId } },
        // Lets a deletion sent while the tab closes finish.
        keepalive: true,
      });
      unwrapApiResult(result);
    },
    onSuccess: (_data, projectId) => {
      void queryClient.invalidateQueries({ queryKey: ["v2", "projects"] });
      queryClient.removeQueries({ queryKey: ["v2", "project", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["v2", "assets"] });
    },
  });
}

export function useUploadDocument() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ projectId, projectName, file }: { projectId?: string; projectName?: string; file: File }) => {
      let targetProjectId = projectId;
      if (!targetProjectId) {
        const baseName = projectName?.trim() || file.name.replace(/\.[^.]+$/, "") || "Novo projeto";
        const created = unwrapApiResult(
          await apiClient.POST("/v2/projects", { body: { name: baseName.slice(0, 120) } }),
        );
        targetProjectId = created.id;
      }

      if (file.size <= DIRECT_UPLOAD_LIMIT_BYTES) {
        const result = await apiClient.POST("/v2/projects/{project_id}/documents", {
          params: { path: { project_id: targetProjectId } },
          body: file as unknown as string,
          bodySerializer: (b) => b as BodyInit,
          headers: {
            "Content-Type": file.type || "application/octet-stream",
            "X-Filename": encodeURIComponent(file.name),
          },
        });
        return unwrapApiResult(result) as unknown as DocumentDetailView;
      }

      const buffer = await file.arrayBuffer();
      const sha256 = await sha256Hex(buffer);
      const presigned = unwrapApiResult(
        await apiClient.POST("/v2/uploads", {
          body: {
            project_id: targetProjectId,
            size: file.size,
            sha256,
            filename: file.name,
          },
        }),
      );
      const putHeaders = new Headers(presigned.headers);
      const csrf = getCsrfToken();
      if (csrf && presigned.url.startsWith("/")) {
        putHeaders.set("X-CSRF-Token", csrf);
      }
      const putUrl = presigned.url.startsWith("http") ? presigned.url : `${apiBaseUrl()}${presigned.url}`;
      const putRes = await globalThis.fetch(putUrl, {
        method: "PUT",
        headers: putHeaders,
        body: file,
        credentials: presigned.url.startsWith("/") ? "include" : "omit",
      });
      if (!putRes.ok) {
        throw toV2ApiError(putRes.status, await putRes.json().catch(() => null), putRes);
      }
      return unwrapApiResult(
        await apiClient.POST("/v2/uploads/{upload_id}/complete", {
          params: { path: { upload_id: presigned.upload_id } },
        }),
      ) as unknown as DocumentDetailView;
    },
    onSuccess: (doc) => {
      queryClient.setQueryData(["v2", "document", doc.id], doc);
      queryClient.setQueryData(["v2", "selection", doc.id], doc.selection);
      void queryClient.invalidateQueries({ queryKey: ["v2", "projects"] });
      void queryClient.invalidateQueries({ queryKey: ["v2", "project", doc.project_id] });
      void queryClient.invalidateQueries({ queryKey: ["v2", "usage"] });
    },
  });
}

export function useDocument(docId: string | null, options?: { enabled?: boolean }) {
  return useQuery<DocumentDetailView>({
    queryKey: ["v2", "document", docId],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/documents/{document_id}", {
        params: { path: { document_id: docId! } },
      });
      return unwrapApiResult(result) as unknown as DocumentDetailView;
    },
    enabled: Boolean(docId) && (options?.enabled ?? true),
    refetchInterval: (query) => {
      return query.state.data?.status === "inspecting" ? 1_500 : false;
    },
  });
}

export function useDeleteDocument() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, { documentId: string; projectId?: string }>({
    mutationFn: async ({ documentId }) => {
      const result = await apiClient.DELETE("/v2/documents/{document_id}", {
        params: { path: { document_id: documentId } },
      });
      unwrapApiResult(result);
    },
    onSuccess: (_data, { documentId, projectId }) => {
      queryClient.removeQueries({ queryKey: ["v2", "document", documentId] });
      queryClient.removeQueries({ queryKey: ["v2", "selection", documentId] });
      if (projectId) {
        void queryClient.invalidateQueries({ queryKey: ["v2", "project", projectId] });
      }
      void queryClient.invalidateQueries({ queryKey: ["v2", "projects"] });
    },
  });
}

export function useSelection(docId: string | null, options?: { enabled?: boolean }) {
  return useQuery<SelectionV2>({
    queryKey: ["v2", "selection", docId],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/documents/{document_id}/selection", {
        params: { path: { document_id: docId! } },
      });
      return unwrapApiResult(result) as unknown as SelectionV2;
    },
    enabled: Boolean(docId) && (options?.enabled ?? true),
  });
}

export function useSaveSelection(docId: string | null) {
  const queryClient = useQueryClient();
  return useMutation<SelectionV2, Error, SelectionWriteV2>({
    mutationFn: async (body: SelectionWriteV2) => {
      const result = await apiClient.PUT("/v2/documents/{document_id}/selection", {
        params: { path: { document_id: docId! } },
        body,
      });
      return unwrapApiResult(result) as unknown as SelectionV2;
    },
    onSuccess: (selection) => {
      if (!docId) return;
      queryClient.setQueryData(["v2", "selection", docId], selection);
      queryClient.setQueryData<DocumentDetailView | undefined>(["v2", "document", docId], (prev) =>
        prev ? { ...prev, selection } : prev,
      );
      void queryClient.invalidateQueries({ queryKey: ["v2", "selection-history", docId] });
    },
  });
}

export function useSelectionHistory(docId: string | null, options?: { limit?: number; enabled?: boolean }) {
  return useQuery<SelectionHistoryView>({
    queryKey: ["v2", "selection-history", docId, options?.limit ?? 20],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/documents/{document_id}/selection/history", {
        params: { path: { document_id: docId! }, query: { limit: options?.limit ?? 20 } },
      });
      return unwrapApiResult(result) as unknown as SelectionHistoryView;
    },
    enabled: Boolean(docId) && (options?.enabled ?? false),
  });
}

export function useCreateJob() {
  const queryClient = useQueryClient();
  return useMutation<JobDetailView, Error, { body: JobCreateRequest; idempotencyKey?: string }>({
    mutationFn: async ({ body, idempotencyKey }) => {
      const result = await apiClient.POST("/v2/jobs", {
        body,
        headers: { "Idempotency-Key": idempotencyKey ?? createIdempotencyKey() },
      });
      return unwrapApiResult(result);
    },
    onSuccess: (job) => {
      jobPollStartCache.set(job.id, Date.now());
      queryClient.setQueryData(["v2", "job", job.id], job);
      void queryClient.invalidateQueries({ queryKey: ["v2", "usage"] });
      void queryClient.invalidateQueries({ queryKey: ["v2", "project"] });
    },
  });
}

export function useCancelJob() {
  const queryClient = useQueryClient();
  return useMutation<JobDetailView, Error, string>({
    mutationFn: async (jobId) => {
      const result = await apiClient.POST("/v2/jobs/{job_id}/cancel", {
        params: { path: { job_id: jobId } },
      });
      return unwrapApiResult(result);
    },
    onSuccess: (job) => {
      queryClient.setQueryData(["v2", "job", job.id], job);
    },
  });
}

export function useJob(jobId: string | null, options?: { enabled?: boolean }) {
  return useQuery<JobDetailView>({
    queryKey: ["v2", "job", jobId],
    queryFn: async () => {
      const cached = jobId ? jobEtagCache.get(jobId) : undefined;
      const result = await apiClient.GET("/v2/jobs/{job_id}", {
        params: { path: { job_id: jobId! } },
        headers: cached ? { "If-None-Match": cached.etag } : undefined,
      });
      if (result.response.status === 304 && cached) {
        return cached.data;
      }
      const data = unwrapApiResult(result);
      const etag = result.response.headers.get("etag") ?? result.response.headers.get("ETag");
      if (jobId && etag) {
        jobEtagCache.set(jobId, { etag, data });
      }
      return data;
    },
    enabled: Boolean(jobId) && (options?.enabled ?? true),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (!status || status === "queued" || status === "running") {
        const started = (jobId ? jobPollStartCache.get(jobId) : undefined) ?? Date.now();
        if (jobId && !jobPollStartCache.has(jobId)) {
          jobPollStartCache.set(jobId, started);
        }
        return getJobPollIntervalMs(Math.max(0, Date.now() - started));
      }
      return false;
    },
  });
}

export function useAssets(params?: { projectId?: string }) {
  return useInfiniteQuery({
    queryKey: ["v2", "assets", params?.projectId ?? ""],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }): Promise<Paginated<AssetSummary>> => {
      const result = await apiClient.GET("/v2/assets", {
        params: { query: { project_id: params?.projectId || undefined, cursor: pageParam } },
      });
      return unwrapApiResult(result);
    },
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
}

export function useAssetDetail(assetId: string | null, options?: { enabled?: boolean }) {
  return useQuery<AssetDetail>({
    queryKey: ["v2", "asset", assetId],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/assets/{asset_id}", {
        params: { path: { asset_id: assetId! } },
      });
      return unwrapApiResult(result);
    },
    enabled: Boolean(assetId) && (options?.enabled ?? true),
  });
}

export function useRenameAsset() {
  const queryClient = useQueryClient();
  return useMutation<AssetDetail, Error, { assetId: string; body: AssetUpdateRequest }>({
    mutationFn: async ({ assetId, body }) => {
      const result = await apiClient.PATCH("/v2/assets/{asset_id}", {
        params: { path: { asset_id: assetId } },
        body,
      });
      return unwrapApiResult(result);
    },
    onSuccess: (updated) => {
      queryClient.setQueryData(["v2", "asset", updated.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["v2", "assets"] });
      void queryClient.invalidateQueries({ queryKey: ["v2", "project", updated.project_id] });
    },
  });
}

export function useDeleteAsset() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: async (assetId) => {
      const result = await apiClient.DELETE("/v2/assets/{asset_id}", {
        params: { path: { asset_id: assetId } },
      });
      unwrapApiResult(result);
    },
    onSuccess: (_data, assetId) => {
      queryClient.removeQueries({ queryKey: ["v2", "asset", assetId] });
      void queryClient.invalidateQueries({ queryKey: ["v2", "assets"] });
      void queryClient.invalidateQueries({ queryKey: ["v2", "projects"] });
      void queryClient.invalidateQueries({ queryKey: ["v2", "usage"] });
    },
  });
}

export function useExport() {
  return useMutation<ExportRecord, Error, { request: ExportRequest; idempotencyKey?: string }>({
    mutationFn: async ({ request, idempotencyKey }) => {
      const result = await apiClient.POST("/v2/exports", {
        body: request,
        headers: { "Idempotency-Key": idempotencyKey ?? createIdempotencyKey() },
      });
      return unwrapApiResult(result);
    },
  });
}

export function useExportStatus(exportId: string | null, options?: { enabled?: boolean }) {
  return useQuery<ExportRecord>({
    queryKey: ["v2", "export", exportId],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/exports/{export_id}", {
        params: { path: { export_id: exportId! } },
      });
      return unwrapApiResult(result);
    },
    enabled: Boolean(exportId) && (options?.enabled ?? true),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (!status || status === "queued" || status === "running") {
        return 1_000;
      }
      return false;
    },
  });
}

export function useUsage(options?: { enabled?: boolean }) {
  return useQuery<UsageSummary>({
    queryKey: ["v2", "usage"],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/me/usage");
      return unwrapApiResult(result);
    },
    enabled: options?.enabled ?? true,
  });
}

export function useProfile(options?: { enabled?: boolean }) {
  const queryClient = useQueryClient();
  const query = useQuery<MeView>({
    queryKey: ["v2", "me"],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/me");
      return unwrapApiResult(result);
    },
    enabled: options?.enabled ?? true,
  });

  const updateProfile = useMutation<MeView, Error, UpdateMeRequest>({
    mutationFn: async (body) => {
      const result = await apiClient.PATCH("/v2/me", { body });
      return unwrapApiResult(result);
    },
    onSuccess: (updated) => {
      queryClient.setQueryData(["v2", "me"], updated);
      void queryClient.invalidateQueries({ queryKey: sessionQueryKey });
    },
  });

  return { ...query, updateProfile };
}

export function useChangePassword() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, ChangePasswordRequest>({
    mutationFn: async (body) => {
      const result = await apiClient.PUT("/v2/me/password", { body });
      unwrapApiResult(result);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["v2", "me"] });
      void queryClient.invalidateQueries({ queryKey: sessionQueryKey });
    },
  });
}

export function useUnlinkGoogle() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, void>({
    mutationFn: async () => {
      const result = await apiClient.DELETE("/v2/me/oauth/google");
      unwrapApiResult(result);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["v2", "me"] });
      void queryClient.invalidateQueries({ queryKey: sessionQueryKey });
    },
  });
}

export function useDeleteAccount() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, DeleteAccountRequest>({
    mutationFn: async (body) => {
      const result = await apiClient.DELETE("/v2/me", { body });
      unwrapApiResult(result);
    },
    onSuccess: () => {
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] === "v2" });
    },
  });
}

export function useSessions(options?: { enabled?: boolean }) {
  return useQuery<DeviceSessionListView>({
    queryKey: ["v2", "sessions"],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/auth/sessions");
      return unwrapApiResult(result);
    },
    enabled: options?.enabled ?? true,
  });
}

export function useRevokeSession() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: async (sessionId) => {
      const result = await apiClient.DELETE("/v2/auth/sessions/{session_id}", {
        params: { path: { session_id: sessionId } },
      });
      unwrapApiResult(result);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["v2", "sessions"] });
    },
  });
}
