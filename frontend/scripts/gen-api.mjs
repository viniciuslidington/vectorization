import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const frontendDir = resolve(__dirname, "..");
const repoRoot = resolve(frontendDir, "..");
const outPath = resolve(frontendDir, "lib/api/openapi.ts");
const checkMode = process.argv.includes("--check");

const tempDir = mkdtempSync(join(tmpdir(), "v2-openapi-"));
const specPath = join(tempDir, "openapi.json");
const generatedPath = checkMode ? join(tempDir, "openapi.ts") : outPath;

try {
  execFileSync(
    "uv",
    [
      "run",
      "--locked",
      "--all-extras",
      "python",
      "-c",
      [
        "import copy, json, os, sys",
        "os.environ.setdefault('APP_ENV', 'dev')",
        "os.environ.setdefault('DATABASE_URL', 'postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization')",
        "from logo_vectorization.product.api import create_app",
        "from logo_vectorization.product.settings import load_settings",
        "app = create_app(load_settings())",
        "spec = copy.deepcopy(app.openapi())",
        "spec['info'] = {'title': 'Vetoriza Product API v2', 'version': '2.0.0'}",
        "spec['paths'] = {p: item for p, item in spec.get('paths', {}).items() if p.startswith('/v2/')}",
        "with open(sys.argv[1], 'w', encoding='utf-8') as f: json.dump(spec, f)",
      ].join("\n"),
      specPath,
    ],
    { cwd: repoRoot, stdio: "inherit" },
  );

  execFileSync(
    resolve(frontendDir, "node_modules/.bin/openapi-typescript"),
    [specPath, "-o", generatedPath],
    { cwd: frontendDir, stdio: "inherit" },
  );

  if (checkMode) {
    const expected = readFileSync(generatedPath, "utf8");
    const actual = readFileSync(outPath, "utf8");
    if (expected !== actual) {
      console.error("frontend/lib/api/openapi.ts is out of date. Run `npm --prefix frontend run gen:api`.");
      process.exit(1);
    }
    console.log("frontend/lib/api/openapi.ts is up to date with /v2/openapi.json.");
  }
} finally {
  rmSync(tempDir, { recursive: true, force: true });
}
