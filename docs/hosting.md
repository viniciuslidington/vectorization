# Host the private editor

## Deploy the frontend and FastAPI to Vercel

Import the repository into **one Vercel project** with the repository root (`.`) as the Root Directory. The checked-in `vercel.json` builds the static Next.js editor from `frontend/` and runs FastAPI from `Dockerfile.api`. The browser uses one HTTPS origin. Vercel routes `/v1/*`, `/healthz`, and `/openapi.json` to Python. [Vercel Services (Beta)](https://vercel.com/docs/services) · [Container runtime](https://vercel.com/docs/functions/runtimes/container)

1. The Vercel project `viniciuslidingtons-projects/vectorization` uses the Neon resource `vectorization-db` in `iad1`. Production receives the managed pooled connection to `neondb`. Development and Preview have environment-specific `DATABASE_URL` values for `vectorization_development` and `vectorization_preview` with separate PostgreSQL login roles. Preview deployments share the preview database. The API and worker initialize the eight `vec_*` tables at startup. [Manage the Neon resource](https://vercel.com/d/dashboard/integrations/neon/icfg_BmAWzBADrsVVBBdiyntJTwSm/resources/store_o8E0HIsDANYEXTro)
2. Configure the following environment variables **before deploying**. Enter secrets in Vercel Project Settings.

   | Variable | Value |
   | --- | --- |
   | `DATABASE_URL` | PostgreSQL connection string for this environment, with TLS enabled for a remote database. |
   | `VECTORIZATION_ACCESS_KEY` | Private editor key. Generate it with `openssl rand -hex 32` and use separate keys for Production and Preview. |
   | `VECTORIZATION_PUBLIC_ORIGIN` | Exact public HTTPS origin, e.g. `https://logos.example.com`. Set it for Production. Preview can use the deployment-specific `https://$VERCEL_URL` automatically when system environment variables are enabled. Open the exact configured origin. |
   | `PORT` | `8080`, the port exposed by the non-root API container. |

3. Deploy from the root using the Vercel Git integration or `vercel deploy` for a preview. In production, Vercel runs one Python daemon in `iad1` to consume PostgreSQL jobs. Place the API and database near the worker, or adjust the worker region in `vercel.json`. The daemon consumes provisioned memory while idle. Vercel currently runs daemons only in Production. In Preview the open editor processes one region per authenticated `POST /v1/jobs/{id}/advance`. API clients testing a preview can call that endpoint until the job reaches a terminal state. [Vercel Daemons (Beta)](https://vercel.com/docs/daemons)
4. On the deployment URL, check `GET /healthz`, open `/mesa`, sign in, upload a PDF, process a region and download its SVG. The Linux runtime must support Landlock ABI 3 and seccomp for both the API and the worker. Each checks isolation at startup. In Production, also check the daemon logs and that a queued job completes. A successful image build alone cannot establish those runtime capabilities.

The local Docker smoke test passed on native Linux ARM64. The AMD64 image built successfully on Apple Silicon, but the emulated process could not load its seccomp filter. Use the deployment smoke test above to verify the target kernel.

Workspaces expire after one hour. Removing a workspace deletes its documents, intermediate uploads, jobs and results from the live database. Browser login sessions last eight hours. Provider backups follow the database provider’s retention settings.

The editor sends files larger than 4 MiB in parts and accepts up to 25 MiB per document. Large exports use streamed HTTP responses. Each individual inspection, preview processing step or export is subject to the configured Function duration. [Vercel Functions limits](https://vercel.com/docs/functions/limitations)

## Host on a single Docker instance

Use the root Dockerfile to run the static Next.js editor and the FastAPI API in one Linux container. Configure one service instance and one worker. Login sessions, uploaded documents, and processing jobs live in memory. Restarting the service clears them. Download any results you want to keep.

## Configure the service

The Linux host needs Landlock ABI 3 or newer. Its container policy must allow the Landlock syscalls. The image installs `libseccomp2`, runs as a non-root user, and checks the document worker sandbox before accepting requests. Choose a host that supports these restrictions. [Docker seccomp profile](https://github.com/moby/profiles/blob/main/seccomp/default.json)

1. Build from the repository root using `docker build -t vectorization .` or configure the platform to build the root Dockerfile.
2. Set `VECTORIZATION_PUBLIC_ORIGIN` to the public HTTPS address, for example `https://vetorizacao.example.com`. Use the exact browser origin, without a trailing slash or path.
3. Generate your personal access key with `openssl rand -hex 32`. Save it in your password manager and set `VECTORIZATION_ACCESS_KEY` as a runtime secret.
4. Route HTTPS traffic for that address to the container on `PORT` (default `8080`). Preserve the public `Host` header and keep the container port private to the proxy. Use `GET /healthz` with the public host name for health checks.
5. Open the public address, choose **Acessar a mesa**, enter the access key in the dialog, and upload a synthetic PDF or image in `/mesa` to check processing on the target host.

The browser receives an HTTPS-only session cookie that expires after eight hours. **Sair da conta** revokes the browser session immediately. To rotate the access key and revoke every session, replace the secret and restart the service. [Cookie settings](https://developer.mozilla.org/en-US/docs/Web/Security/Practical_implementation_guides/Cookies)

## Test login over HTTPS locally

From the repository root, build the frontend with `npm --prefix frontend ci` and `npm --prefix frontend run build`. Run `uv sync --locked --all-extras` and `npm --prefix frontend exec -- playwright install chromium`. Then start a disposable test instance with a self-signed certificate and a temporary access key.

```sh
test_tls_dir=$(mktemp -d)
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost \
  -keyout "$test_tls_dir/key.pem" -out "$test_tls_dir/cert.pem"
export VECTORIZATION_PUBLIC_ORIGIN=https://localhost:8644
export VECTORIZATION_ACCESS_KEY=$(openssl rand -hex 32)
.venv/bin/uvicorn --factory logo_vectorization.product.api:create_hosted_app \
  --port 8644 --ssl-keyfile "$test_tls_dir/key.pem" \
  --ssl-certfile "$test_tls_dir/cert.pem" &
test_server=$!
curl --fail --silent --insecure --retry 10 --retry-connrefused --retry-delay 1 \
  "$VECTORIZATION_PUBLIC_ORIGIN/healthz"
VECTORIZATION_TEST_ORIGIN="$VECTORIZATION_PUBLIC_ORIGIN" \
  VECTORIZATION_TEST_ACCESS_KEY="$VECTORIZATION_ACCESS_KEY" \
  npm --prefix frontend test -- hosted.spec.ts
kill "$test_server"
unset VECTORIZATION_ACCESS_KEY VECTORIZATION_PUBLIC_ORIGIN
```

Use a throwaway instance and key for Playwright runs because failure traces can record form input. Delete the temporary certificate directory when finished.
