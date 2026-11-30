# Host the private editor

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
