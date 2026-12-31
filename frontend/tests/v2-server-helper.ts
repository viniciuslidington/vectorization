import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdtemp, readFile, readdir, rm, stat } from "node:fs/promises";
import http from "node:http";
import net from "node:net";
import { tmpdir } from "node:os";
import { extname, normalize, resolve } from "node:path";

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
  const candidates = clean === "" ? ["index.html"] : [clean, `${clean}.html`, `${clean}/index.html`];

  for (const candidate of candidates) {
    const abs = resolve(OUT_DIR, normalize(candidate));
    if (abs !== OUT_DIR && !abs.startsWith(`${OUT_DIR}/`)) continue;
    try {
      const info = await stat(abs);
      if (info.isFile()) {
        return {
          path: abs,
          contentType: MIME_TYPES[extname(abs).toLowerCase()] ?? "application/octet-stream",
        };
      }
    } catch {
      // continue
    }
  }
  return null;
}

export type V2TestStack = {
  origin: string;
  apiOrigin: string;
  dbUrl: string;
  stop: () => Promise<void>;
  markEmailVerified: (email: string) => void;
  /** Leaves the account as one created with Google. */
  removePassword: (email: string) => void;
  passwordResetToken: (email: string) => Promise<string | null>;
};

export async function startV2TestStack(dbUrl: string, options?: { withWorker?: boolean }): Promise<V2TestStack> {
  const apiPort = await getFreePort();
  const proxyPort = await getFreePort();
  const origin = `http://127.0.0.1:${proxyPort}`;
  const apiOrigin = `http://127.0.0.1:${apiPort}`;
  const tempRoot = await mkdtemp(resolve(tmpdir(), "v2-pw-"));
  const blobRoot = resolve(tempRoot, "blobs");

  const dbName = `vec_e2e_${randomUUID().replaceAll("-", "").slice(0, 16)}`;
  const isolatedRes = spawnSync(
    "uv",
    [
      "run",
      "--locked",
      "--all-extras",
      "python",
      "-c",
      [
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
      ].join("\n"),
    ],
    {
      cwd: REPO_ROOT,
      env: { ...process.env, BASE_DB_URL: dbUrl, ISOLATED_DB_NAME: dbName },
      encoding: "utf8",
    },
  );
  if (isolatedRes.status !== 0) {
    throw new Error(`Isolated DB setup failed: ${isolatedRes.stderr || isolatedRes.stdout}`);
  }
  const isolatedDbUrl = isolatedRes.stdout.trim().split(/\r?\n/).at(-1)!;

  const env: NodeJS.ProcessEnv = {
    ...process.env,
    ENV: "test",
    APP_ENV: "test",
    DATABASE_URL: isolatedDbUrl,
    AUTH_MODE: "accounts",
    AUTH_JWT_SECRET: `test-jwt-secret-${randomUUID()}-padding-32-bytes`,
    AUTH_CSRF_SECRET: `test-csrf-secret-${randomUUID()}-padding-32-bytes`,
    AUTH_ISSUER: origin,
    APP_ORIGINS: origin,
    STORAGE_BACKEND: "fs",
    STORAGE_FS_ROOT: blobRoot,
    STORAGE_SIGNING_SECRET: `test-storage-secret-${randomUUID()}-32b`,
    MAIL_PROVIDER: "console",
    MAIL_CONSOLE_DIR: resolve(tempRoot, "mail"),
    AUTH_SIGNUP_MODE: "open",
  };

  const apiProc: ChildProcess = spawn(
    "uv",
    [
      "run",
      "--locked",
      "--all-extras",
      "uvicorn",
      "logo_vectorization.product.api:create_app",
      "--factory",
      "--host",
      "127.0.0.1",
      "--port",
      String(apiPort),
    ],
    { cwd: REPO_ROOT, env, stdio: "pipe" },
  );

  let workerProc: ChildProcess | null = null;
  if (options?.withWorker) {
    workerProc = spawn(
      "uv",
      ["run", "--locked", "--all-extras", "python", "-m", "logo_vectorization.product.worker"],
      { cwd: REPO_ROOT, env, stdio: "inherit" },
    );
  }

  // Wait for API healthz
  const deadline = Date.now() + 25_000;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${apiOrigin}/healthz`);
      if (res.ok) break;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 250));
  }

  const proxyServer = http.createServer(async (req, res) => {
    const url = new URL(req.url ?? "/", origin);
    if (url.pathname.startsWith("/v2/") || url.pathname.startsWith("/_dev/")) {
      const target = `${apiOrigin}${url.pathname}${url.search}`;
      const chunks: Buffer[] = [];
      for await (const chunk of req) {
        chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk));
      }
      const headers = new Headers();
      for (const [k, v] of Object.entries(req.headers)) {
        if (v === undefined || k.toLowerCase() === "host" || k.toLowerCase() === "content-length") continue;
        headers.set(k, Array.isArray(v) ? v.join(", ") : v);
      }
      const upstream = await fetch(target, {
        method: req.method,
        headers,
        body: req.method === "GET" || req.method === "HEAD" ? undefined : Buffer.concat(chunks),
        redirect: "manual",
      });
      res.statusCode = upstream.status;
      upstream.headers.forEach((value, key) => {
        if (key.toLowerCase() === "transfer-encoding") return;
        if (key.toLowerCase() === "set-cookie") {
          const existing = res.getHeader("set-cookie");
          const list = Array.isArray(existing) ? existing.map(String) : existing ? [String(existing)] : [];
          res.setHeader("set-cookie", [...list, value]);
        } else if (key.toLowerCase() === "location") {
          res.setHeader(key, value.replace(apiOrigin, origin));
        } else {
          res.setHeader(key, value);
        }
      });
      const buf = Buffer.from(await upstream.arrayBuffer());
      res.end(buf);
      return;
    }

    const file = await findStaticFile(url.pathname);
    if (!file) {
      res.statusCode = 404;
      res.end("Not found");
      return;
    }
    res.setHeader("Content-Type", file.contentType);
    res.end(await readFile(file.path));
  });

  await new Promise<void>((resolveListen) => proxyServer.listen(proxyPort, "127.0.0.1", resolveListen));

  function updateUser(email: string, assignment: string) {
    const res = spawnSync(
      "uv",
      [
        "run",
        "--locked",
        "--all-extras",
        "python",
        "-c",
        `import os, sys, psycopg; conn = psycopg.connect(os.environ['DATABASE_URL']); conn.execute("UPDATE users SET ${assignment} WHERE email = %s", (sys.argv[1],)); conn.commit(); conn.close()`,
        email,
      ],
      { cwd: REPO_ROOT, env, encoding: "utf8" },
    );
    if (res.status !== 0) {
      throw new Error(`Failed to update the user: ${res.stderr}`);
    }
  }

  return {
    origin,
    apiOrigin,
    dbUrl,
    markEmailVerified: (email) => updateUser(email, "email_verified_at = now()"),
    removePassword: (email) => updateUser(email, "password_hash = NULL"),
    passwordResetToken: async (email) => {
      const mailDir = resolve(tempRoot, "mail");
      const names = await readdir(mailDir).catch(() => [] as string[]);
      for (const name of names.filter((item) => item.includes("_reset_password_"))) {
        const mail = JSON.parse(await readFile(resolve(mailDir, name), "utf8")) as { to: string; data: { link: string } };
        if (mail.to === email) return new URL(mail.data.link).searchParams.get("token");
      }
      return null;
    },
    stop: async () => {
      proxyServer.close();
      apiProc.kill("SIGTERM");
      workerProc?.kill("SIGTERM");
      await rm(tempRoot, { recursive: true, force: true });
      spawnSync(
        "uv",
        [
          "run",
          "--locked",
          "--all-extras",
          "python",
          "-c",
          [
            "import os, psycopg",
            "base = os.environ['BASE_DB_URL']",
            "name = os.environ['ISOLATED_DB_NAME']",
            "with psycopg.connect(base, autocommit=True) as conn:",
            "    conn.execute(f'DROP DATABASE IF EXISTS {name} WITH (FORCE)')",
          ].join("\n"),
        ],
        { cwd: REPO_ROOT, env: { ...process.env, BASE_DB_URL: dbUrl, ISOLATED_DB_NAME: dbName }, encoding: "utf8" },
      );
    },
  };
}

export async function signUpViaUi(page: Page, origin: string, email: string, password: string, name = "Usuária Teste") {
  await page.goto(`${origin}/cadastro`);
  await page.getByLabel("Nome (opcional)").fill(name);
  await page.getByLabel(/^Email/).fill(email);
  await page.getByLabel(/^Senha/).fill(password);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Criar conta grátis" }).click();
  await expect(page).toHaveURL(/\/app$/);
}
