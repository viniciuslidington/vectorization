"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient, createIdempotencyKey, unwrapApiResult } from "./client";
import type {
  AssetSummary,
  ExportRecord,
  ExportRequest,
  JobSummary,
  Paginated,
  ProjectDetail,
  ProjectSummary,
  SessionUser,
  UsageSummary,
} from "./types";

/**
 * Backoff polling schedule per SPEC-16 PROC-06:
 * 1s during the first 10s, 2s up to 30s, then 5s.
 */
export function getJobPollIntervalMs(elapsedMs: number): number {
  if (elapsedMs < 10_000) return 1_000;
  if (elapsedMs < 30_000) return 2_000;
  return 5_000;
}

export function useProjects(params?: { q?: string; cursor?: string; limit?: number; enabled?: boolean }) {
  return useQuery<Paginated<ProjectSummary>>({
    queryKey: ["v2", "projects", params?.q ?? "", params?.cursor ?? "", params?.limit ?? 24],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/projects", {
        params: { query: { q: params?.q, cursor: params?.cursor, limit: params?.limit } },
      });
      return unwrapApiResult(result);
    },
    enabled: params?.enabled ?? false,
  });
}

export function useProject(id: string | null, options?: { enabled?: boolean }) {
  return useQuery<ProjectDetail>({
    queryKey: ["v2", "project", id],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/projects/{id}", {
        params: { path: { id: id! } },
      });
      return unwrapApiResult(result);
    },
    enabled: Boolean(id) && (options?.enabled ?? false),
  });
}

export function useDocument(docId: string | null) {
  return useQuery({
    queryKey: ["v2", "document", docId],
    queryFn: async () => {
      throw new Error(`useDocument(${docId}) will be connected to /v2/documents in Phase F4b.`);
    },
    enabled: false,
  });
}

export function useSelection(docId: string | null) {
  return useQuery({
    queryKey: ["v2", "selection", docId],
    queryFn: async () => {
      throw new Error(`useSelection(${docId}) will be connected to /v2/documents/{id}/selection in Phase F4b.`);
    },
    enabled: false,
  });
}

export function useJob(jobId: string | null, options?: { enabled?: boolean }) {
  return useQuery<JobSummary>({
    queryKey: ["v2", "job", jobId],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/jobs/{id}", {
        params: { path: { id: jobId! } },
      });
      return unwrapApiResult(result);
    },
    enabled: Boolean(jobId) && (options?.enabled ?? false),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (!status || status === "queued" || status === "running") {
        const started = query.state.dataUpdatedAt || Date.now();
        return getJobPollIntervalMs(Math.max(0, Date.now() - started));
      }
      return false;
    },
  });
}

export function useAssets(params?: { projectId?: string; cursor?: string; enabled?: boolean }) {
  return useQuery<Paginated<AssetSummary>>({
    queryKey: ["v2", "assets", params?.projectId ?? "", params?.cursor ?? ""],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/assets", {
        params: { query: { project_id: params?.projectId, cursor: params?.cursor } },
      });
      return unwrapApiResult(result);
    },
    enabled: params?.enabled ?? false,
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

export function useUsage(options?: { enabled?: boolean }) {
  return useQuery<UsageSummary>({
    queryKey: ["v2", "usage"],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/me/usage");
      return unwrapApiResult(result);
    },
    enabled: options?.enabled ?? false,
  });
}

export function useProfile(options?: { enabled?: boolean }) {
  const queryClient = useQueryClient();
  const query = useQuery<SessionUser>({
    queryKey: ["v2", "me"],
    queryFn: async () => {
      const result = await apiClient.GET("/v2/me");
      return unwrapApiResult(result);
    },
    enabled: options?.enabled ?? false,
  });

  const updateProfile = useMutation<SessionUser, Error, { display_name: string | null }>({
    mutationFn: async (body) => {
      const result = await apiClient.PATCH("/v2/me", { body });
      return unwrapApiResult(result);
    },
    onSuccess: (updated) => {
      queryClient.setQueryData(["v2", "me"], updated);
      void queryClient.invalidateQueries({ queryKey: ["v2", "session"] });
    },
  });

  return { ...query, updateProfile };
}
