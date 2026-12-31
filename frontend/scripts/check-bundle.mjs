import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const __dirname = dirname(fileURLToPath(import.meta.url));
const frontendDir = resolve(__dirname, "..");
const outDir = resolve(frontendDir, "out");
const editorHtmlPath = resolve(outDir, "app/editor.html");

const MAX_APP_GZIP_BYTES = 300 * 1024; // 300 KB (UX-11)

const html = readFileSync(editorHtmlPath, "utf8");
const matches = html.match(/\/_next\/static\/chunks\/[^"\\]+\.js/g) ?? [];
const chunks = [...new Set(matches)];

if (chunks.length === 0) {
  console.error(`No JS chunks found in ${editorHtmlPath}. Run \`npm --prefix frontend run build\` first.`);
  process.exit(1);
}

let appBytes = 0;
let polyfillBytes = 0;

for (const relPath of chunks) {
  const filePath = resolve(outDir, relPath.replace(/^\/+/, ""));
  const gzipped = gzipSync(readFileSync(filePath)).length;
  const filename = relPath.split("/").at(-1) ?? relPath;
  if (/^polyfills-.*\.js$/.test(filename)) {
    polyfillBytes += gzipped;
  } else {
    appBytes += gzipped;
  }
}

const formatKb = (bytes) => `${(bytes / 1024).toFixed(2)} KB`;
console.log(
  `/app/editor JS gzip bundle: ${formatKb(appBytes)} app (${chunks.length} chunks, excluding ${formatKb(polyfillBytes)} polyfills); limit <= ${formatKb(MAX_APP_GZIP_BYTES)}.`,
);

if (appBytes > MAX_APP_GZIP_BYTES) {
  console.error(
    `Bundle check failed: /app/editor app JS gzip size (${formatKb(appBytes)}) exceeds ${formatKb(MAX_APP_GZIP_BYTES)}.`,
  );
  process.exit(1);
}
