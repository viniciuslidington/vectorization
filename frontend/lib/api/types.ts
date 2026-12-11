export type ApiErrorDetails = {
  limit?: number;
  used?: number;
  resets_at?: string;
  retry_after?: number;
  [key: string]: unknown;
};

export type ApiErrorIssue = {
  code?: string;
  message?: string;
  [key: string]: unknown;
};

export type ApiErrorPayload = ApiErrorDetails & {
  code: string;
  message: string;
  issue?: ApiErrorIssue | null;
  request_id?: string;
  details?: ApiErrorDetails;
};

export type ApiErrorEnvelope = {
  error: ApiErrorPayload;
};

export type AuthProvider = "google";
export type UserStatus = "active" | "disabled" | "pending_deletion";

export type SessionUser = {
  id: string;
  email: string;
  display_name: string;
  email_verified: boolean;
  has_password: boolean;
  providers: AuthProvider[];
};

export type SessionResponse = {
  authenticated: boolean;
  user: SessionUser | null;
  csrf_token: string;
};

export type MeView = {
  id: string;
  email: string;
  display_name: string;
  email_verified: boolean;
  has_password: boolean;
  providers: AuthProvider[];
  status: UserStatus;
  terms_version: string | null;
  accepted_at: string | null;
  created_at: string;
  last_login_at: string | null;
};

export type UpdateMeRequest = {
  display_name: string;
};

export type OkMessageView = {
  message: string;
};

export type RegisterRequest = {
  email: string;
  password: string;
  display_name?: string;
  terms_accepted?: boolean;
  terms_version?: string;
  invite_code?: string;
};

export type LoginRequest = {
  email: string;
  password: string;
};

export type ForgotPasswordRequest = {
  email: string;
};

export type ResetPasswordRequest = {
  token: string;
  password: string;
};

export type VerifyEmailRequest = {
  token: string;
};

export type ProjectSummary = {
  id: string;
  name: string;
  document_count: number;
  asset_count: number;
  thumbnail_url?: string | null;
  created_at: string;
  updated_at: string;
};

export type DocumentStatus = "inspecting" | "ready" | "archived" | "failed";

export type DocumentSummary = {
  id: string;
  project_id: string;
  filename_display: string;
  source_format: "pdf" | "png" | "jpeg" | "webp";
  size_bytes: number;
  status: DocumentStatus;
  page_count: number;
  created_at: string;
  expires_at?: string | null;
};

export type AssetSummary = {
  id: string;
  project_id: string;
  document_id: string;
  name: string;
  preview_url: string;
  svg_url: string;
  strategy: string;
  created_at: string;
};

export type JobKind = "process" | "inspect" | "export";
export type JobStatus = "queued" | "running" | "completed" | "partial" | "failed" | "cancelled";

export type JobSummary = {
  id: string;
  document_id: string;
  kind: JobKind;
  status: JobStatus;
  total: number;
  finished: number;
  stage?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  created_at: string;
  finished_at?: string | null;
};

export type ProjectDetail = ProjectSummary & {
  documents: DocumentSummary[];
  assets: AssetSummary[];
  jobs: JobSummary[];
};

export type Paginated<T> = {
  items: T[];
  next_cursor: string | null;
};

export type UsageSummary = {
  plan: string;
  period: string;
  resets_at: string;
  regions_used: number;
  regions_limit: number;
  storage_bytes_used: number;
  storage_bytes_limit: number;
  max_file_bytes: number;
  max_pages: number;
  max_print_dpi: number;
  print_exports_require_verified_email: boolean;
};

export type ExportRequest = {
  asset_id?: string;
  job_id?: string;
  format: "svg" | "png" | "pdf";
  layout: {
    width_mm: number;
    height_mm: number;
    margin_mm: number;
    dpi?: 150 | 300 | 600;
    outline?: "none" | "white" | "black";
  };
};

export type ExportRecord = {
  export_id: string;
  status: "queued" | "running" | "completed" | "failed";
  download_url?: string | null;
};

/**
 * OpenAPI `/v2` path contract for `openapi-fetch`.
 * Generated `schema.d.ts` from `/v2/openapi.json` replaces this stub in F4b.
 */
export interface paths {
  "/v2/auth/session": {
    get: {
      responses: {
        200: { content: { "application/json": SessionResponse } };
      };
    };
  };
  "/v2/auth/register": {
    post: {
      requestBody: { content: { "application/json": RegisterRequest } };
      responses: {
        201: { content: { "application/json": SessionResponse } };
      };
    };
  };
  "/v2/auth/login": {
    post: {
      requestBody: { content: { "application/json": LoginRequest } };
      responses: {
        204: { content?: never };
      };
    };
  };
  "/v2/auth/refresh": {
    post: {
      responses: {
        204: { content?: never };
      };
    };
  };
  "/v2/auth/logout": {
    post: {
      responses: {
        204: { content?: never };
      };
    };
  };
  "/v2/auth/logout-all": {
    post: {
      responses: {
        204: { content?: never };
      };
    };
  };
  "/v2/auth/password/forgot": {
    post: {
      requestBody: { content: { "application/json": ForgotPasswordRequest } };
      responses: {
        202: { content?: never };
      };
    };
  };
  "/v2/auth/password/reset": {
    post: {
      requestBody: { content: { "application/json": ResetPasswordRequest } };
      responses: {
        204: { content?: never };
      };
    };
  };
  "/v2/auth/verify-email": {
    post: {
      requestBody: { content: { "application/json": VerifyEmailRequest } };
      responses: {
        200: { content: { "application/json": OkMessageView } };
      };
    };
  };
  "/v2/auth/verify-email/resend": {
    post: {
      responses: {
        202: { content?: never };
      };
    };
  };
  "/v2/me": {
    get: {
      responses: {
        200: { content: { "application/json": MeView } };
      };
    };
    patch: {
      requestBody: { content: { "application/json": UpdateMeRequest } };
      responses: {
        200: { content: { "application/json": MeView } };
      };
    };
  };
  "/v2/me/usage": {
    get: {
      responses: {
        200: { content: { "application/json": UsageSummary } };
      };
    };
  };
  "/v2/projects": {
    get: {
      parameters: {
        query?: { cursor?: string; limit?: number; q?: string };
      };
      responses: {
        200: { content: { "application/json": Paginated<ProjectSummary> } };
      };
    };
    post: {
      requestBody: { content: { "application/json": { name: string } } };
      responses: {
        201: { content: { "application/json": ProjectSummary } };
      };
    };
  };
  "/v2/projects/{id}": {
    get: {
      parameters: { path: { id: string } };
      responses: {
        200: { content: { "application/json": ProjectDetail } };
      };
    };
  };
  "/v2/assets": {
    get: {
      parameters: { query?: { project_id?: string; cursor?: string } };
      responses: {
        200: { content: { "application/json": Paginated<AssetSummary> } };
      };
    };
  };
  "/v2/jobs/{id}": {
    get: {
      parameters: { path: { id: string } };
      responses: {
        200: { content: { "application/json": JobSummary } };
      };
    };
  };
  "/v2/exports": {
    post: {
      requestBody: { content: { "application/json": ExportRequest } };
      responses: {
        202: { content: { "application/json": ExportRecord } };
      };
    };
  };
  "/v2/exports/{id}": {
    get: {
      parameters: { path: { id: string } };
      responses: {
        200: { content: { "application/json": ExportRecord } };
      };
    };
  };
}
