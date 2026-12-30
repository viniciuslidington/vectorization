import { expect, test } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdtemp, readdir, readFile, rm, stat } from "node:fs/promises";
import http from "node:http";
import net from "node:net";
import { tmpdir } from "node:os";
import { extname, normalize, resolve } from "node:path";

const testDatabaseUrl = process.env.VECTORIZATION_TEST_DATABASE_URL?.trim();

test.skip(
  !testDatabaseUrl,
  "Requires VECTORIZATION_TEST_DATABASE_URL for real FastAPI + Postgres auth E2E tests.",
);

const FRONTEND_DIR = resolve(__dirname, "..");
const REPO_ROOT = resolve(FRONTEND_DIR, "..");
const OUT_DIR = resolve(FRONTEND_DIR, "out");

const MIME_TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
  ".xml": "application/xml; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".ico": "image/x-icon",
  ".woff2": "font/woff2",
};

async function getFreePort(): Promise<number> {
  return new Promise((resolvePort, reject) => {
    const srv = net.createServer();
    srv.once("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      if (!addr || typeof addr === "string") {
        srv.close(() => reject(new Error("Failed to resolve free port")));
        return;
      }
      const { port } = addr;
      srv.close(() => resolvePort(port));
    });
  });
}

async function findStaticFile(pathname: string): Promise<{ path: string; contentType: string } | null> {
  const clean = decodeURIComponent(pathname).replace(/^\/+/, "");
  const candidates = clean === ""
    ? ["index.html"]
    : [clean, `${clean}.html`, `${clean}/index.html`];

  for (const candidate of candidates) {
    const abs = resolve(OUT_DIR, normalize(candidate));
    if (abs !== OUT_DIR && !abs.startsWith(`${OUT_DIR}/`)) continue;
    try {
      const info = await stat(abs);
      if (info.isFile()) {
        const ext = extname(abs);
        return { path: abs, contentType: MIME_TYPES[ext] ?? "application/octet-stream" };
      }
    } catch {
      // try next candidate
    }
  }
  return null;
}

function isApiProxyPath(pathname: string): boolean {
  return (
    pathname === "/v2" ||
    pathname.startsWith("/v2/") ||
    pathname === "/healthz" ||
    pathname === "/readyz"
  );
}

async function startProxyServer(apiPort: number): Promise<{ server: http.Server; origin: string }> {
  const proxyPort = await getFreePort();
  const server = http.createServer(async (req, res) => {
    const rawUrl = req.url ?? "/";
    const pathname = rawUrl.split("?", 1)[0];

    if (isApiProxyPath(pathname)) {
      const headers = { ...req.headers, host: `127.0.0.1:${apiPort}` };
      const upstream = http.request(
        {
          hostname: "127.0.0.1",
          port: apiPort,
          path: rawUrl,
          method: req.method,
          headers,
        },
        (upstreamRes) => {
          res.writeHead(upstreamRes.statusCode ?? 502, upstreamRes.headers);
          upstreamRes.pipe(res);
        },
      );
      upstream.on("error", (err) => {
        if (!res.headersSent) {
          res.writeHead(502, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ error: { code: "BAD_GATEWAY", message: err.message } }));
        } else {
          res.destroy();
        }
      });
      req.on("aborted", () => upstream.destroy());
      req.pipe(upstream);
      return;
    }

    const match = await findStaticFile(pathname);
    if (!match) {
      res.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("Not found");
      return;
    }
    const body = await readFile(match.path);
    res.writeHead(200, { "Content-Type": match.contentType });
    res.end(body);
  });

  await new Promise<void>((resolveListen, reject) => {
    server.once("error", reject);
    server.listen(proxyPort, "127.0.0.1", () => resolveListen());
  });

  return { server, origin: `http://127.0.0.1:${proxyPort}` };
}

function runPython(script: string, extraEnv?: Record<string, string>): string {
  const result = spawnSync(
    "uv",
    ["run", "--locked", "--all-extras", "python", "-c", script],
    {
      cwd: REPO_ROOT,
      env: { ...process.env, ...extraEnv },
      encoding: "utf-8",
    },
  );
  if (result.status !== 0) {
    throw new Error(
      `Python helper failed (exit ${result.status}):\n${result.stdout}\n${result.stderr}`,
    );
  }
  return result.stdout.trim();
}

function createIsolatedDb(baseDbUrl: string): string {
  const dbName = `vec_e2e_${randomUUID().replaceAll("-", "").slice(0, 16)}`;
  const script = [
    "import os, psycopg",
    "from urllib.parse import urlsplit, urlunsplit",
    "from logo_vectorization.product.migrations import upgrade",
    "base = os.environ['BASE_DB_URL']",
    "name = os.environ['ISOLATED_DB_NAME']",
    "with psycopg.connect(base, autocommit=True) as conn:",
    "    conn.execute(f'CREATE DATABASE {name}')",
    "parts = urlsplit(base)",
    "isolated = urlunsplit((parts.scheme, parts.netloc, f'/{name}', parts.query, parts.fragment))",
    "upgrade(isolated)",
    "print(isolated)",
  ].join("\n");
  return runPython(script, { BASE_DB_URL: baseDbUrl, ISOLATED_DB_NAME: dbName });
}

function dropIsolatedDb(baseDbUrl: string, isolatedDbUrl: string): void {
  const dbName = new URL(isolatedDbUrl).pathname.replace(/^\/+/, "");
  if (!dbName.startsWith("vec_e2e_")) return;
  const script = [
    "import os, psycopg",
    "base = os.environ['BASE_DB_URL']",
    "name = os.environ['ISOLATED_DB_NAME']",
    "with psycopg.connect(base, autocommit=True) as conn:",
    "    conn.execute(f'DROP DATABASE IF EXISTS {name} WITH (FORCE)')",
  ].join("\n");
  runPython(script, { BASE_DB_URL: baseDbUrl, ISOLATED_DB_NAME: dbName });
}

async function waitForReadyz(apiPort: number, child: ChildProcess, logs: string[]): Promise<void> {
  const deadline = Date.now() + 20_000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      throw new Error(`uvicorn exited early (${child.exitCode}):\n${logs.join("")}`);
    }
    try {
      const res = await fetch(`http://127.0.0.1:${apiPort}/readyz`);
      if (res.ok) return;
    } catch {
      // retry until ready
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`Timed out waiting for uvicorn /readyz:\n${logs.join("")}`);
}

async function flushOutboxAndReadVerifyToken(
  mailDir: string,
  backendEnv: Record<string, string>,
): Promise<string> {
  const script = [
    "from logo_vectorization.product.worker import create_worker",
    "w = create_worker()",
    "try:",
    "    count = w.outbox.process_batch()",
    "    print(count)",
    "finally:",
    "    w.close()",
  ].join("\n");
  const processed = Number(runPython(script, backendEnv));
  expect(processed).toBeGreaterThanOrEqual(1);

  const files = (await readdir(mailDir))
    .filter((name) => name.includes("_verify_email_") && name.endsWith(".json"))
    .sort();
  expect(files.length).toBeGreaterThanOrEqual(1);

  const latest = JSON.parse(await readFile(resolve(mailDir, files.at(-1)!), "utf-8")) as {
    template: string;
    to: string;
    data: { link?: string };
  };
  expect(latest.template).toBe("verify_email");
  const link = latest.data?.link;
  expect(link).toBeTruthy();
  const token = new URL(link!).searchParams.get("token");
  expect(token).toBeTruthy();
  return token!;
}

test.describe("Real FastAPI + Postgres + ConsoleMailer auth flow (SPEC-13 §6)", () => {
  let isolatedDbUrl: string | null = null;
  let mailDir: string | null = null;
  let apiChild: ChildProcess | null = null;
  let proxyServer: http.Server | null = null;
  let proxyOrigin = "";
  let backendEnv: Record<string, string> = {};

  test.beforeAll(async () => {
    if (!testDatabaseUrl) return;

    isolatedDbUrl = createIsolatedDb(testDatabaseUrl);
    mailDir = await mkdtemp(resolve(tmpdir(), "vetoriza-e2e-mail-"));
    const apiPort = await getFreePort();
    const proxy = await startProxyServer(apiPort);
    proxyServer = proxy.server;
    proxyOrigin = proxy.origin;

    backendEnv = {
      ENV: "test",
      DATABASE_URL: isolatedDbUrl,
      AUTH_MODE: "accounts",
      MAIL_PROVIDER: "console",
      MAIL_CONSOLE_DIR: mailDir,
      APP_ORIGINS: proxyOrigin,
      FRONTEND_BASE_URL: proxyOrigin,
      SIGNUP_MODE: "open",
      SIGNUP_BLOCK_DISPOSABLE: "true",
    };

    const logs: string[] = [];
    apiChild = spawn(
      "uv",
      [
        "run",
        "--locked",
        "--all-extras",
        "uvicorn",
        "--factory",
        "logo_vectorization.product.api:create_app",
        "--host",
        "127.0.0.1",
        "--port",
        String(apiPort),
        "--log-level",
        "warning",
      ],
      {
        cwd: REPO_ROOT,
        env: { ...process.env, ...backendEnv },
        stdio: ["ignore", "pipe", "pipe"],
      },
    );
    apiChild.stdout?.on("data", (chunk: Buffer) => logs.push(chunk.toString("utf-8")));
    apiChild.stderr?.on("data", (chunk: Buffer) => logs.push(chunk.toString("utf-8")));

    await waitForReadyz(apiPort, apiChild, logs);
  });

  test.afterAll(async () => {
    if (apiChild && apiChild.exitCode === null && apiChild.signalCode === null) {
      apiChild.kill("SIGTERM");
      await new Promise<void>((resolveExit) => {
        const timer = setTimeout(() => {
          apiChild?.kill("SIGKILL");
          resolveExit();
        }, 3000);
        apiChild?.once("exit", () => {
          clearTimeout(timer);
          resolveExit();
        });
      });
    }
    if (proxyServer) {
      await new Promise<void>((resolveClose) => proxyServer!.close(() => resolveClose()));
    }
    if (mailDir) {
      await rm(mailDir, { recursive: true, force: true });
    }
    if (testDatabaseUrl && isolatedDbUrl) {
      dropIsolatedDb(testDatabaseUrl, isolatedDbUrl);
    }
  });

  test("cadastro -> email token from ConsoleMailer -> verificação -> logout -> login -> refresh -> logout-all", async ({ page }) => {
    const email = `e2e-${randomUUID().slice(0, 8)}@grafica-teste.com.br`;
    const password = "Vetoriza#Forte2026!";
    const displayName = "Ana E2E";

    // 1. Cadastro
    await page.goto(`${proxyOrigin}/cadastro`);
    await page.getByLabel(/^Email/).fill(email);
    await page.getByLabel(/^Senha/).fill(password);
    await page.getByLabel("Nome (opcional)").fill(displayName);
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Criar conta grátis" }).click();

    await expect(page).toHaveURL(/\/app$/);
    await expect(page.getByRole("heading", { name: "Início" })).toBeVisible();
    await expect(page.getByText(/Confirme seu email para liberar exportações para impressão/)).toBeVisible();

    const initialSession = await page.evaluate(async () => {
      const res = await fetch("/v2/auth/session", { credentials: "include" });
      return res.json() as Promise<{
        authenticated: boolean;
        csrf_token: string;
        user: { email: string; display_name: string; email_verified: boolean } | null;
      }>;
    });
    expect(initialSession.authenticated).toBe(true);
    expect(initialSession.csrf_token).toBeTruthy();
    expect(initialSession.user?.email).toBe(email);
    expect(initialSession.user?.display_name).toBe(displayName);
    expect(initialSession.user?.email_verified).toBe(false);

    // 2. Read verification token from ConsoleMailer output after outbox flush
    const verifyToken = await flushOutboxAndReadVerifyToken(mailDir!, backendEnv);

    // 3. Verificação
    await page.goto(`${proxyOrigin}/verificar-email?token=${encodeURIComponent(verifyToken)}`);
    await expect(page.getByText(/Email confirmado!/)).toBeVisible();
    await page.getByRole("link", { name: "Abrir aplicativo" }).click();
    await expect(page).toHaveURL(/\/app$/);
    await expect(page.getByText(/Confirme seu email para liberar exportações para impressão/)).toHaveCount(0);

    const meAfterVerify = await page.evaluate(async () => {
      const res = await fetch("/v2/me", { credentials: "include" });
      return { status: res.status, body: await res.json() as { email_verified: boolean; display_name: string } };
    });
    expect(meAfterVerify.status).toBe(200);
    expect(meAfterVerify.body.email_verified).toBe(true);
    expect(meAfterVerify.body.display_name).toBe(displayName);

    // 4. Logout
    await page.getByRole("button", { name: /Menu da conta/ }).click();
    await page.getByRole("menuitem", { name: "Sair" }).click();
    await expect(page).toHaveURL(/\/entrar$/);

    await page.goto(`${proxyOrigin}/app`);
    await expect(page).toHaveURL(/\/entrar\?voltar=%2Fapp/);

    // 5. Login
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Senha").fill(password);
    await page.getByRole("button", { name: "Entrar" }).click();
    await expect(page).toHaveURL(/\/app$/);
    await expect(page.getByRole("heading", { name: "Início" })).toBeVisible();
    await expect(page.getByText(/Confirme seu email para liberar exportações para impressão/)).toHaveCount(0);

    // 6. Refresh
    const refreshStatus = await page.evaluate(async () => {
      const res = await fetch("/v2/auth/refresh", { method: "POST", credentials: "include" });
      return res.status;
    });
    expect(refreshStatus).toBe(204);

    await page.reload();
    await expect(page.getByRole("heading", { name: "Início" })).toBeVisible();

    // An expired access cookie disappears from the browser; the refresh cookie renews it
    await page.context().clearCookies({ name: "__Host-vz_at" });
    await page.reload();
    await expect(page.getByRole("heading", { name: "Início" })).toBeVisible();
    expect((await page.context().cookies()).some((cookie) => cookie.name === "__Host-vz_at")).toBe(true);

    // 7. Logout-all
    await page.goto(`${proxyOrigin}/app/conta`);
    await expect(page.getByRole("heading", { name: "Conta", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Sair de todos os dispositivos" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "Sair de todos os dispositivos" }).click();
    await expect(page).toHaveURL(/\/entrar(?:\?|$)/);

    const postLogoutAll = await page.evaluate(async () => {
      const [sessionRes, refreshRes] = await Promise.all([
        fetch("/v2/auth/session", { credentials: "include" }),
        fetch("/v2/auth/refresh", { method: "POST", credentials: "include" }),
      ]);
      return {
        session: await sessionRes.json() as { authenticated: boolean; user: unknown; csrf_token: string },
        refreshStatus: refreshRes.status,
      };
    });
    expect(postLogoutAll.session).toEqual({
      authenticated: false,
      user: null,
      csrf_token: "",
    });
    expect(postLogoutAll.refreshStatus).toBe(401);
  });
});
