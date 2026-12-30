# Product API v2

The product backend is a modular monolith (`src/logo_vectorization/product/`) organized by domain: `identity`, `library`, `processing`, `delivery`, `storage`, `entitlements`, and `platform`. All routes are served under `/v2/*` with user-owned resources, cursor pagination (`?cursor=&limit=` → `{items, next_cursor}`), and `Idempotency-Key` support on job and export creation.

The OpenAPI schema is published at `GET /v2/openapi.json` and used to generate TypeScript types in `frontend/lib/api/openapi.ts` (`npm --prefix frontend run gen:api`).

## Error envelope & security boundary

Failures return `{"error":{"code":"…","message":"…","issue":null,"request_id":"…"}}` (or a sanitized core `issue` when applicable). Every `/v2/*` request receives an `X-Request-ID` header and JSON structured logging. Mutating `/v2/*` requests enforce `Origin` allowlist checks and `X-CSRF-Token` double-submit protection (except CSRF-exempt auth entrypoints).

## Endpoints

### Identity (`/v2/auth/*`, `/v2/me`)

Cookie-based JWT access (`__Host-vz_at` / `vz_at`) and rotating opaque refresh tokens (`__Secure-vz_rt` / `vz_rt`):

| Operation | Description |
| --- | --- |
| `GET /v2/auth/session` | Returns current authentication state and user summary. |
| `POST /v2/auth/register` | Creates an account and queues email verification. |
| `POST /v2/auth/login` | Authenticates with email and password, setting session cookies. |
| `POST /v2/auth/refresh` | Rotates the refresh token and issues fresh session cookies. |
| `POST /v2/auth/logout` | Revokes the current session and clears cookies. |
| `POST /v2/auth/logout-all` | Revokes all active sessions for the user. |
| `GET /v2/auth/sessions` | Lists active sessions for the authenticated user. |
| `DELETE /v2/auth/sessions/{session_id}` | Revokes a specific session. |
| `POST /v2/auth/verify-email` | Confirms email ownership from a verification token. |
| `POST /v2/auth/verify-email/resend` | Resends the verification email (rate-limited). |
| `POST /v2/auth/password/forgot` | Sends a password reset email. |
| `POST /v2/auth/password/reset` | Completes a password reset with a valid token. |
| `GET /v2/auth/oauth/google/start` | Starts Google OIDC PKCE sign-in. |
| `GET /v2/auth/oauth/google/callback` | Completes Google OIDC sign-in or account linking. |
| `GET /v2/me` | Returns the authenticated user's profile. |
| `PATCH /v2/me` | Updates profile fields (e.g., display name). |
| `PUT /v2/me/password` | Changes password (requires current password). |
| `DELETE /v2/me` | Deletes the user account and owned resources. |
| `DELETE /v2/me/oauth/google` | Unlinks Google OAuth when another auth method exists. |
| `GET /v2/me/export` | Exports user account and library metadata (LGPD). |
| `GET /v2/me/usage` | Returns plan limits and current usage counters. |

### Library (`/v2/projects`, `/v2/uploads`, `/v2/documents`, `/v2/assets`)

| Operation | Description |
| --- | --- |
| `GET /v2/projects` | Lists user projects with cursor pagination. |
| `POST /v2/projects` | Creates a project. |
| `GET /v2/projects/{project_id}` | Returns project details and documents. |
| `PATCH /v2/projects/{project_id}` | Renames or updates a project. |
| `DELETE /v2/projects/{project_id}` | Deletes a project and its documents. |
| `POST /v2/uploads/presign` | Reserves an upload and returns a presigned object-storage PUT URL. |
| `POST /v2/uploads/{upload_id}/complete` | Finalizes an upload and triggers source inspection. |
| `POST /v2/documents` | Direct upload fallback for small files (`application/octet-stream`). |
| `GET /v2/documents/{document_id}` | Returns source metadata, pages, detections, and current selection. |
| `GET /v2/documents/{document_id}/pages/{index}/preview` | Redirects (302) to a signed preview PNG URL. |
| `DELETE /v2/documents/{document_id}` | Soft-deletes a document and schedules blob purge. |
| `GET /v2/documents/{document_id}/selection` | Returns the current selection and revision. |
| `PUT /v2/documents/{document_id}/selection` | Updates selection regions with optimistic locking (`expected_revision`). |
| `GET /v2/documents/{document_id}/selections/history` | Lists historical selection revisions. |
| `GET /v2/assets` | Lists approved vector assets with cursor pagination. |
| `GET /v2/assets/{asset_id}` | Returns asset metadata and provenance. |
| `PATCH /v2/assets/{asset_id}` | Updates asset metadata (e.g., name). |
| `DELETE /v2/assets/{asset_id}` | Deletes an asset. |
| `GET /v2/assets/{asset_id}/svg` | Redirects (302) to a signed SVG download URL. |
| `GET /v2/assets/{asset_id}/preview` | Redirects (302) to a signed preview PNG URL. |

### Processing & Delivery (`/v2/jobs`, `/v2/exports`)

| Operation | Description |
| --- | --- |
| `POST /v2/jobs` | Queues a vectorization job for a document (`Idempotency-Key` required). Returns 202. |
| `GET /v2/jobs` | Lists user jobs with cursor pagination. |
| `GET /v2/jobs/{job_id}` | Returns job status (`queued`, `running`, `completed`, `partial`, `failed`, `cancelled`), ETag, and per-region outcomes. |
| `POST /v2/jobs/{job_id}/cancel` | Requests cancellation of a queued or running job. |
| `POST /v2/exports` | Creates a physical print/SVG/PNG/PDF export (`Idempotency-Key` required). Fast exports return synchronously; heavy exports (e.g., 600 DPI PNG, batch PDF) queue asynchronously (202). |
| `GET /v2/exports/{export_id}` | Returns export status and signed download URL when completed. |

Print and outline rendering runs inside a sandboxed subprocess (`logo_vectorization.product.processing._print_worker`) using Typst for PDF, resvg for SVG rasterization, and striped PNG encoding above 8 million pixels, for exports up to 16,384 px / 144M px.

### Health & Observability

| Operation | Description |
| --- | --- |
| `GET /healthz` | Liveness check (`{"status": "ok"}`). |
| `GET /readyz` | Readiness check verifying Postgres connectivity, Alembic head revision, and object storage (`200` or `503`). |
| `GET /v2/metrics` | Prometheus text metrics (also exposed at `/metrics` outside OpenAPI). |

## Local development

Start PostgreSQL 17 and S3-compatible object storage (MinIO/Silo) with Docker Compose:

```sh
docker compose up -d --wait postgres minio
docker compose run --rm minio-init
```

Apply database migrations and run the API + worker:

```sh
DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization \
  uv run --locked --all-extras logo-vectorize-migrate

DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization \
  uv run --locked --all-extras uvicorn --factory logo_vectorization.product.api:create_app --port 8765

DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization \
  uv run --locked --all-extras python -m logo_vectorization.product.worker
```

For the Next.js frontend:

```sh
npm --prefix frontend ci
npm --prefix frontend run check:api
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

Run the Playwright suite (requires `VECTORIZATION_TEST_DATABASE_URL` for full `/v2` E2E specs):

```sh
npm --prefix frontend exec -- playwright install chromium
VECTORIZATION_TEST_DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization \
  npm --prefix frontend test
```
