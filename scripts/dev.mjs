#!/usr/bin/env node
/**
 * Local development launcher that serves Next.js (`next dev`) and FastAPI
 * (`uvicorn --reload`) behind a single loopback origin without needing `next build`.
 */

import { spawn, spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { parseEnv } from "node:util";

const repoRoot = path.resolve(import.meta.dirname, "..");
const frontendDir = path.join(repoRoot, "frontend");
const nextBin = path.join(
  frontendDir,
  "node_modules",
  ".bin",
  process.platform === "win32" ? "next.cmd" : "next",
);

function parsePort(value, fallback, name) {
  if (value === undefined) return fallback;
  const parsed = Number(value);
  if (!Number.isInteger(parsed) || parsed < 1 || parsed > 65535) {
    console.error(`Invalid ${name}: ${value}`);
    process.exit(1);
  }
  return parsed;
}

const args = process.argv.slice(2);
let cliPort;
for (let i = 0; i < args.length; i += 1) {
  if (args[i] === "--port" && args[i + 1]) {
    cliPort = args[i + 1];
    i += 1;
  } else if (args[i]?.startsWith("--port=")) {
    cliPort = args[i].slice("--port=".length);
  } else if (args[i] === "--help" || args[i] === "-h") {
    console.log(
      "Usage: node scripts/dev.mjs [--neon] [--port PORT]\n" +
        "Use --frontend-only to connect to a separately running FastAPI server.\n" +
        "Env overrides: DEV_PORT (default 3000), NEXT_PORT (default 3001), API_PORT (default 8765)",
    );
    process.exit(0);
  }
}

const useNeon = args.includes("--neon");
const frontendOnly = args.includes("--frontend-only");
const apiEnv = { ...process.env };
const webEnv = { ...process.env };
if (useNeon && !frontendOnly) {
  const envPath = path.join(repoRoot, ".env.local");
  let databaseUrl = process.env.DATABASE_URL;
  if (!databaseUrl) {
    try {
      databaseUrl = parseEnv(readFileSync(envPath, "utf8")).DATABASE_URL;
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }
  }
  if (!databaseUrl) {
    console.error("Missing development DATABASE_URL. Run vercel env pull .env.local from the repository root.");
    process.exit(1);
  }
  apiEnv.DATABASE_URL = databaseUrl;
  const migration = spawnSync(
    "uv",
    ["run", "--locked", "--all-extras", "logo-vectorize-migrate"],
    { cwd: repoRoot, env: apiEnv, stdio: "inherit" },
  );
  if (migration.error) {
    console.error(`Failed to run database migrations: ${migration.error.message}`);
    process.exit(1);
  }
  if (migration.status !== 0) {
    process.exit(migration.status ?? 1);
  }
}
if (useNeon) {
  delete webEnv.DATABASE_URL;
  webEnv.NEXT_PUBLIC_VECTORIZATION_ENV = "development";
}

async function isPortFree(port) {
  const connected = await new Promise((resolve) => {
    const sock = net.connect({ host: "127.0.0.1", port });
    sock.once("connect", () => {
      sock.destroy();
      resolve(true);
    });
    sock.once("error", () => resolve(false));
  });
  if (connected) return false;

  return new Promise((resolve) => {
    const probe = net.createServer();
    probe.once("error", () => resolve(false));
    probe.once("listening", () => {
      probe.close(() => resolve(true));
    });
    probe.listen(port, "127.0.0.1");
  });
}

async function resolvePort(envValue, preferred, name) {
  if (envValue !== undefined) {
    return parsePort(envValue, preferred, name);
  }
  if (await isPortFree(preferred)) return preferred;
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once("error", reject);
    probe.once("listening", () => {
      const address = probe.address();
      const port = typeof address === "object" && address ? address.port : preferred;
      probe.close(() => resolve(port));
    });
    probe.listen(0, "127.0.0.1");
  });
}

const devPort = parsePort(cliPort ?? process.env.DEV_PORT, 3000, "DEV_PORT");
const nextPort = await resolvePort(process.env.NEXT_PORT, 3001, "NEXT_PORT");
const apiPort = frontendOnly
  ? parsePort(process.env.API_PORT, 8765, "API_PORT")
  : await resolvePort(process.env.API_PORT, 8765, "API_PORT");

const allowedOrigins = new Set([
  `http://127.0.0.1:${devPort}`,
  `http://localhost:${devPort}`,
]);

function isApiPath(rawUrl) {
  const pathname = (rawUrl ?? "/").split("?", 1)[0];
  return (
    pathname === "/v2" ||
    pathname.startsWith("/v2/") ||
    pathname.startsWith("/_dev/") ||
    pathname === "/healthz" ||
    pathname === "/readyz" ||
    pathname === "/openapi.json"
  );
}

function sendError(res, status, code, message) {
  if (res.headersSent) {
    res.destroy();
    return;
  }
  const body = JSON.stringify({ error: { code, message, issue: null } });
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
  });
  res.end(body);
}

const server = http.createServer((req, res) => {
  const apiRequest = isApiPath(req.url);
  if (apiRequest && req.headers.origin && !allowedOrigins.has(req.headers.origin)) {
    sendError(res, 403, "ORIGIN_REJECTED", "Use a same-origin client.");
    return;
  }

  const targetPort = apiRequest ? apiPort : nextPort;
  const headers = { ...req.headers, host: `127.0.0.1:${targetPort}` };
  if (apiRequest && headers.origin) {
    headers.origin = `http://127.0.0.1:${apiPort}`;
  }

  const upstream = http.request(
    {
      hostname: "127.0.0.1",
      port: targetPort,
      path: req.url,
      method: req.method,
      headers,
    },
    (upstreamRes) => {
      res.writeHead(upstreamRes.statusCode ?? 502, upstreamRes.headers);
      upstreamRes.pipe(res);
    },
  );

  upstream.on("error", () => {
    const targetName = apiRequest ? "API backend" : "Next.js dev server";
    sendError(
      res,
      502,
      "DEV_UPSTREAM_UNAVAILABLE",
      `${targetName} is starting or reloading on 127.0.0.1:${targetPort}.`,
    );
  });

  req.on("aborted", () => upstream.destroy());
  req.pipe(upstream);
});

server.on("upgrade", (req, clientSocket, head) => {
  const targetPort = isApiPath(req.url) ? apiPort : nextPort;
  const upstreamSocket = net.connect(targetPort, "127.0.0.1", () => {
    const headerLines = [`${req.method} ${req.url} HTTP/${req.httpVersion}`];
    for (let i = 0; i < req.rawHeaders.length; i += 2) {
      const name = req.rawHeaders[i];
      const value =
        name.toLowerCase() === "host"
          ? `127.0.0.1:${targetPort}`
          : req.rawHeaders[i + 1];
      headerLines.push(`${name}: ${value}`);
    }
    upstreamSocket.write(`${headerLines.join("\r\n")}\r\n\r\n`);
    if (head.length > 0) upstreamSocket.write(head);
    upstreamSocket.pipe(clientSocket);
    clientSocket.pipe(upstreamSocket);
  });

  const closeBoth = () => {
    clientSocket.destroy();
    upstreamSocket.destroy();
  };
  upstreamSocket.on("error", closeBoth);
  clientSocket.on("error", closeBoth);
});

const children = [];
let shuttingDown = false;

function shutdown(exitCode = 0) {
  if (shuttingDown) return;
  shuttingDown = true;
  process.exitCode = exitCode;
  server.close();
  for (const child of children) {
    if (child.exitCode === null && child.signalCode === null) {
      child.kill("SIGTERM");
    }
  }
  setTimeout(() => {
    for (const child of children) {
      if (child.exitCode === null && child.signalCode === null) {
        child.kill("SIGKILL");
      }
    }
    process.exit(exitCode);
  }, 2000).unref();
  if (children.every((child) => child.exitCode !== null || child.signalCode !== null)) {
    process.exit(exitCode);
  }
}

function startProcess(label, command, commandArgs, cwd, env) {
  const child = spawn(command, commandArgs, {
    cwd,
    stdio: "inherit",
    env,
  });
  children.push(child);
  child.on("error", (err) => {
    if (!shuttingDown) {
      console.error(`[${label}] failed to start: ${err.message}`);
      shutdown(1);
    }
  });
  child.on("exit", (code, signal) => {
    if (!shuttingDown) {
      const detail = signal ? `signal ${signal}` : `code ${code ?? 0}`;
      console.error(`[${label}] exited unexpectedly (${detail})`);
      shutdown(code && code !== 0 ? code : 1);
    } else if (
      children.every((c) => c.exitCode !== null || c.signalCode !== null)
    ) {
      process.exit(process.exitCode ?? 0);
    }
  });
  return child;
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));

server.on("error", (err) => {
  console.error(`Dev proxy failed on 127.0.0.1:${devPort}: ${err.message}`);
  shutdown(1);
});

server.listen(devPort, "127.0.0.1", () => {
  console.log(
    `\nLocal dev proxy: http://127.0.0.1:${devPort}\n` +
      `  Frontend (Next.js HMR): http://127.0.0.1:${nextPort}\n` +
      `  Backend (${frontendOnly ? "external FastAPI" : "FastAPI reload"}): http://127.0.0.1:${apiPort}\n`,
  );

  if (!frontendOnly) startProcess(
    "api",
    "uv",
    [
      "run",
      "--locked",
      "--all-extras",
      "uvicorn",
      "--factory",
      useNeon ? "logo_vectorization.product.api:create_development_app" : "logo_vectorization.product.api:create_app",
      "--reload",
      "--reload-dir",
      "src/logo_vectorization",
      "--host",
      "127.0.0.1",
      "--port",
      String(apiPort),
    ],
    repoRoot,
    apiEnv,
  );

  startProcess(
    "web",
    nextBin,
    [
      "dev",
      "--webpack",
      "--hostname",
      "127.0.0.1",
      "--port",
      String(nextPort),
    ],
    frontendDir,
    webEnv,
  );
});
