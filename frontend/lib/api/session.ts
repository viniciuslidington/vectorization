"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  apiClient,
  broadcastAuthSync,
  clearCsrfToken,
  refreshSessionSingleFlight,
  setCsrfToken,
  unwrapApiResult,
} from "./client";
import type {
  ForgotPasswordRequest,
  LoginRequest,
  RegisterRequest,
  ResetPasswordRequest,
  SessionResponse,
  VerifyEmailRequest,
} from "./types";

export const sessionQueryKey = ["v2", "session"] as const;

async function readSession(): Promise<SessionResponse> {
  return unwrapApiResult(await apiClient.GET("/v2/auth/session"));
}

export async function fetchSession(): Promise<SessionResponse> {
  let data = await readSession();
  // This route answers 200 even without an access cookie, so an expired one
  // looks signed out until the refresh cookie has been tried.
  if (!data.authenticated && (await refreshSessionSingleFlight())) {
    data = await readSession();
  }
  setCsrfToken(data.authenticated && data.csrf_token ? data.csrf_token : null);
  return data;
}

export function useSession(options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: sessionQueryKey,
    queryFn: fetchSession,
    enabled: options?.enabled ?? true,
    staleTime: 60_000,
    retry: false,
  });
}

export function useLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: LoginRequest) => {
      const result = await apiClient.POST("/v2/auth/login", { body });
      unwrapApiResult(result);
      return fetchSession();
    },
    onSuccess: (session) => {
      queryClient.setQueryData(sessionQueryKey, session);
      broadcastAuthSync("refreshed");
    },
  });
}

export function useRegister() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: RegisterRequest) => {
      const result = await apiClient.POST("/v2/auth/register", { body });
      const created = unwrapApiResult(result);
      if (created?.csrf_token) {
        setCsrfToken(created.csrf_token);
        return created;
      }
      return fetchSession();
    },
    onSuccess: (session) => {
      queryClient.setQueryData(sessionQueryKey, session);
      broadcastAuthSync("refreshed");
    },
  });
}

export function useLogout() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const result = await apiClient.POST("/v2/auth/logout");
      unwrapApiResult(result);
    },
    onSettled: () => {
      clearCsrfToken();
      queryClient.setQueryData<SessionResponse>(sessionQueryKey, {
        authenticated: false,
        user: null,
        csrf_token: "",
      });
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] === "v2" && q.queryKey[1] !== "session" });
      broadcastAuthSync("logged_out");
    },
  });
}

export function useLogoutAll() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const result = await apiClient.POST("/v2/auth/logout-all");
      unwrapApiResult(result);
    },
    onSettled: () => {
      clearCsrfToken();
      queryClient.setQueryData<SessionResponse>(sessionQueryKey, {
        authenticated: false,
        user: null,
        csrf_token: "",
      });
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] === "v2" && q.queryKey[1] !== "session" });
      broadcastAuthSync("logged_out");
    },
  });
}

export function useForgotPassword() {
  return useMutation({
    mutationFn: async (body: ForgotPasswordRequest) => {
      const result = await apiClient.POST("/v2/auth/password/forgot", { body });
      unwrapApiResult(result);
    },
  });
}

export function useResetPassword() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: ResetPasswordRequest) => {
      const result = await apiClient.POST("/v2/auth/password/reset", { body });
      unwrapApiResult(result);
      return fetchSession();
    },
    onSuccess: (session) => {
      queryClient.setQueryData(sessionQueryKey, session);
      broadcastAuthSync("refreshed");
    },
  });
}

export function useVerifyEmail() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: VerifyEmailRequest) => {
      const result = await apiClient.POST("/v2/auth/verify-email", { body });
      unwrapApiResult(result);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: sessionQueryKey });
      broadcastAuthSync("refreshed");
    },
  });
}

export function useResendVerification() {
  return useMutation({
    mutationFn: async () => {
      const result = await apiClient.POST("/v2/auth/verify-email/resend");
      unwrapApiResult(result);
    },
  });
}
