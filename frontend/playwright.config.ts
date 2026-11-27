import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";

const port = process.env.M10_TEST_PORT ?? "8766";
const baseURL = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  use: { baseURL, channel: process.env.PLAYWRIGHT_CHANNEL, trace: "retain-on-failure" },
  webServer: {
    command: "uv run --locked --all-extras logo-vectorize-api --port " + port + " --editor frontend/out",
    cwd: resolve(process.cwd(), ".."),
    url: baseURL,
    timeout: 30_000,
  },
});
