import type { components, paths } from "./openapi";

export type { components, paths };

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

type Schemas = components["schemas"];

export type AuthProvider = "google";
export type UserStatus = Schemas["UserStatus"];
export type SessionUser = Schemas["SessionUserView"];
export type SessionResponse = Schemas["SessionView"];
export type MeView = Schemas["MeView"];
export type UpdateMeRequest = Schemas["UpdateMeRequest"];
export type ChangePasswordRequest = Schemas["ChangePasswordRequest"];
export type DeleteAccountRequest = Schemas["DeleteAccountRequest"];
export type DeviceSessionView = Schemas["DeviceSessionView"];
export type DeviceSessionListView = Schemas["DeviceSessionListView"];
export type OkMessageView = Schemas["OkMessageView"];
export type RegisterRequest = Schemas["RegisterRequest"];
export type LoginRequest = Schemas["LoginRequest"];
export type ForgotPasswordRequest = Schemas["ForgotPasswordRequest"];
export type ResetPasswordRequest = Schemas["ResetPasswordRequest"];
export type VerifyEmailRequest = Schemas["VerifyEmailRequest"];

export type ProjectSummary = Schemas["ProjectSummary"];
export type ProjectDetail = Schemas["ProjectDetail"];
export type ProjectCreateRequest = Schemas["ProjectCreateRequest"];
export type ProjectUpdateRequest = Schemas["ProjectUpdateRequest"];

export type SourceFormat = Schemas["SourceFormat"];
export type DocumentStatus = Schemas["DocumentStatus"];
export type DocumentSummary = Schemas["DocumentSummary"];
export type DocumentDetailView = Schemas["DocumentDetailView"];
export type PageViewV2 = Schemas["PageViewV2"];

export type Box = Schemas["BBox"];
export type Background = Schemas["BackgroundPolicy"];
export type DetectionStatus = Schemas["DetectionStatus"];
export type LogoInstance = Schemas["LogoInstance"];
export type DetectionResult = Schemas["DetectionResult"];
export type RegionV2 = Schemas["RegionV2"];
export type RegionDraftV2 = Schemas["RegionDraftV2"];
export type SelectionV2 = Schemas["SelectionV2"];
export type SelectionWriteV2 = Schemas["SelectionWriteV2"];
export type SelectionHistoryEntry = Schemas["SelectionHistoryEntry"];
export type SelectionHistoryView = Schemas["SelectionHistoryView"];

export type AssetSummary = Schemas["AssetSummary"];
export type AssetDetail = Schemas["AssetDetail"];
export type AssetUpdateRequest = Schemas["AssetUpdateRequest"];

export type JobKind = Schemas["JobKind"];
export type JobStage = Schemas["JobStage"];
export type JobStatus = Schemas["logo_vectorization__product__processing__models__JobStatus"];
export type JobSummary = Schemas["JobSummaryView"];
export type JobDetailView = Schemas["JobDetailView"];
export type JobRegionView = Schemas["JobRegionView"];
export type JobCreateRequest = Schemas["JobCreateRequest"];
export type RegionOutcomeStatus = Schemas["RegionOutcomeStatus"];

export type UploadCreateRequest = Schemas["UploadCreateRequest"];
export type UploadCreateResponse = Schemas["UploadCreateResponse"];

export type Paginated<T> = {
  items: T[];
  next_cursor?: string | null;
};

export type UsageSummary = Schemas["UsageSummaryView"];

export type ExportFormat = Schemas["ExportFormat"];
export type ExportStatus = Schemas["ExportStatus"];
export type ExportLayout = Schemas["ExportLayout"];
export type ExportRequest = Schemas["ExportCreateRequest"];
export type ExportRecord = Schemas["ExportView"];
export type PrintDpi = Schemas["PrintDpi"];
export type OutlineStyle = Schemas["OutlineStyle"];
