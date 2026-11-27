import { expect, test } from "@playwright/test";
import type { Download, Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";
import type { DocumentView, Job } from "../lib/api";

const root = resolve(process.cwd(), "..");
let pdf: Buffer;
let multipage: Buffer;

function fixture(pages: number) {
  return execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
import sys
import pymupdf

with pymupdf.open() as source:
    for _ in range(int(sys.argv[1])):
        page = source.new_page(width=800, height=220)
        page.draw_rect(page.rect, color=None, fill=(0.1, 0.15, 0.25))
        for index, x in enumerate((45, 230, 415, 600)):
            color = (0.9, 0.4, 0.35) if index % 2 else (0.25, 0.7, 0.45)
            page.draw_rect((x, 54, x + 110, 164), color=None, fill=color)
    sys.stdout.buffer.write(source.tobytes(no_new_id=True))
`, String(pages)], { cwd: root });
}

test.beforeAll(() => {
  pdf = fixture(1);
  multipage = fixture(2);
});

async function openFixture(page: Page, buffer = pdf) {
  await page.goto("/");
  const upload = page.waitForResponse((response) => new URL(response.url()).pathname === "/v1/documents");
  const chooser = page.waitForEvent("filechooser");
  await page.getByLabel("Escolher arquivo", { exact: true }).click();
  await (await chooser).setFiles({ name: "quatro-logos.pdf", mimeType: "application/pdf", buffer });
  const response = await upload;
  expect(response.status()).toBe(201);
  await expect(page.getByRole("img", { name: "Prévia da página 1" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Selecionar região.*na prévia$/ })).toHaveCount(4);
  return await response.json() as DocumentView;
}

async function download(page: Page, button: string): Promise<Download> {
  const event = page.waitForEvent("download");
  await page.getByRole("button", { name: button }).first().click();
  return event;
}

test("edits the four-logo detection, processes two regions and downloads their independent SVGs", async ({ page }, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const original = await openFixture(page);
  const originalLeft = original.selection.regions[0].bbox[0];
  const left = page.getByRole("spinbutton", { name: "Esquerda" });
  await left.fill(String(Math.max(0, originalLeft - 0.005) * 100));
  await expect(page.getByText("Os limites serão aplicados ao salvar ou processar.")).toBeVisible();
  await page.getByRole("checkbox", { name: "Processar região 2", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "Processar região 4", exact: true }).uncheck();
  const revisionResponse = page.waitForResponse((response) => response.request().method() === "PUT" && response.url().endsWith("/selection"));
  await page.getByRole("button", { name: "Processar seleção" }).click();
  const selection = await (await revisionResponse).json();
  expect(selection.actor).toBeTruthy();
  expect(selection.revision).toBe(1);
  expect(selection.regions[0].origin_ids).toEqual(original.selection.regions[0].origin_ids);
  expect(selection.regions[0].bbox[0]).toBeLessThan(originalLeft);
  expect(selection.regions[0].bbox.slice(1)).toEqual(original.selection.regions[0].bbox.slice(1));
  const result = page.getByRole("region", { name: "Processamento" });
  await expect(result.getByRole("status")).toHaveText("Concluído · 2 de 2 regiões", { timeout: 20_000 });
  await expect(result.getByRole("button", { name: "Baixar SVG" })).toHaveCount(2);

  const assetResponse = Promise.withResolvers<void>();
  await page.route("**/assets/**", async (route) => {
    await assetResponse.promise;
    await route.continue();
  }, { times: 1 });
  await result.getByRole("button", { name: "Comparar" }).first().click();
  const compare = page.getByRole("region", { name: "Comparação do SVG aprovado" });
  const comparisonHeading = compare.getByRole("heading", { name: "Comparação visual" });
  await expect(comparisonHeading).toBeFocused();
  await expect(compare.locator('[data-surface="checker"]')).toHaveCount(2);
  await compare.getByLabel("Fundo da prévia").selectOption("dark");
  const loadingSvg = compare.getByText("Carregando SVG…");
  await expect(loadingSvg).toHaveCSS("color", "rgb(255, 255, 255)");
  await expect(loadingSvg).toHaveCSS("background-color", "rgb(31, 31, 31)");
  assetResponse.resolve();
  for (const name of ["Região original do documento", "SVG aprovado"]) {
    await expect.poll(() => compare.getByRole("img", { name }).evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
  }
  await expect(compare.locator('[data-surface="dark"]')).toHaveCount(2);
  await compare.getByLabel("Fundo da prévia").selectOption("light");
  await expect(compare.locator('[data-surface="light"]')).toHaveCount(2);

  const svg = await download(page, "Baixar SVG");
  const zip = await download(page, "Baixar ZIP");
  expect(svg.suggestedFilename()).toBe("logo-1.svg");
  expect(zip.suggestedFilename()).toBe("logos.zip");
  execFileSync("uv", ["run", "--locked", "python", "-c", `
import hashlib, json, pathlib, sys, zipfile

with zipfile.ZipFile(sys.argv[1]) as archive:
    info = json.loads(archive.read("manifest.json"))
    assert [item["id"] for item in info["selection"]["regions"] if item["enabled"]] == sys.argv[3:]
    assert len(info["assets"]) == 2
    for asset in info["assets"]:
        assert hashlib.sha256(archive.read(asset["file"])).hexdigest() == asset["sha256"]
    assert archive.read(info["assets"][0]["file"]) == pathlib.Path(sys.argv[2]).read_bytes()
`, await zip.path(), await svg.path(), ...selection.regions.filter((item: { enabled: boolean }) => item.enabled).map((item: { id: string }) => item.id)], { cwd: root });

  await expect.poll(() => page.locator(".canvas-space").evaluate((canvas) => canvas.scrollWidth - canvas.clientWidth)).toBe(0);
  await page.screenshot({ path: testInfo.outputPath("editor-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 850 });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await result.getByRole("button", { name: "Comparar" }).first().click();
  await expect(comparisonHeading).toBeFocused();
  await expect(compare.locator(".asset-frame.crop")).toBeInViewport({ ratio: 0.8 });
  await page.screenshot({ path: testInfo.outputPath("editor-mobile.png"), fullPage: true });
  expect(errors).toEqual([]);
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeVisible();
});

test("records merge and split, exposes partial outcomes and protects assets", async ({ page, request }) => {
  const document = await openFixture(page);
  await page.getByRole("checkbox", { name: "Marcar região 3 para união" }).check();
  await page.getByRole("checkbox", { name: "Marcar região 4 para união" }).check();
  await page.getByRole("button", { name: "Unir marcadas" }).click();
  await expect(page.getByText("Região unida", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Região 1", exact: true }).click();
  await page.getByRole("button", { name: "Dividir em colunas" }).click();
  await page.getByRole("checkbox", { name: "Processar região 2", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "Processar região 4", exact: true }).uncheck();
  const finished = page.waitForResponse(async (response) => {
    if (!response.url().includes("/v1/jobs/") || response.request().method() !== "GET") return false;
    return (await response.json()).status === "partial";
  });
  await page.getByRole("button", { name: "Processar seleção" }).click();
  const job = await (await finished).json() as Job;
  const results = page.getByRole("region", { name: "Processamento" });
  await expect(results.getByRole("status")).toHaveText("Resultado parcial · 2 de 2 regiões");
  await expect(results.getByText(/Em revisão/)).toBeVisible();
  await expect(results.getByRole("button", { name: "Baixar SVG" })).toHaveCount(1);

  const outsider = await (await request.post("/v1/workspaces")).json();
  const headers = { Authorization: `Bearer ${outsider.token}` };
  for (const path of [`/v1/documents/${document.id}`, `/v1/jobs/${job.id}`, job.bundle_url, ...job.regions.map((item) => item.asset_url)]) {
    if (path) expect((await request.get(path, { headers })).status()).toBe(404);
  }
  await request.delete("/v1/workspace", { headers });
  await page.getByRole("button", { name: "Descartar arquivo" }).click();
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
});

test("denies a mislabeled active document and permits a subsequent valid upload", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeEnabled();
  const rejected = page.waitForResponse((response) => new URL(response.url()).pathname === "/v1/documents");
  await page.getByLabel("Escolher arquivo", { exact: true }).setInputFiles({
    name: "invalido.pdf", mimeType: "application/pdf", buffer: Buffer.from("<svg><script>alert(1)</script></svg>"),
  });
  expect((await rejected).status()).toBe(422);
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/inválid|incompatível/);
  await expect(page.getByRole("img", { name: /Prévia da página/ })).toHaveCount(0);
  const chooser = page.waitForEvent("filechooser");
  await page.getByLabel("Escolher arquivo", { exact: true }).click();
  await (await chooser).setFiles({ name: "quatro-logos.pdf", mimeType: "application/pdf", buffer: pdf });
  await expect(page.getByRole("img", { name: "Prévia da página 1" })).toBeVisible();
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
});

test("keeps the active region after changing pages during a selection save", async ({ page }) => {
  await openFixture(page, multipage);
  await page.getByRole("checkbox", { name: "Processar região 2", exact: true }).uncheck();
  const { promise, resolve } = Promise.withResolvers<void>();
  await page.route(/\/v1\/documents\/[^/]+\/selection$/, async (route) => {
    await promise;
    await route.continue();
  });
  const pending = page.waitForRequest(/\/v1\/documents\/[^/]+\/selection$/);
  const persisted = page.waitForResponse(/\/v1\/documents\/[^/]+\/selection$/);
  await page.getByRole("button", { name: "Salvar seleção" }).click();
  await pending;
  await page.getByLabel("Página", { exact: true }).selectOption("1");
  await page.getByRole("button", { name: "Região 3", exact: true }).click();
  resolve();
  expect((await persisted).status()).toBe(200);
  await expect(page.getByRole("button", { name: "Salvar seleção" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Região 3", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("spinbutton", { name: "Esquerda" })).toBeVisible();
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
});

test("shows loading when returning to a page with an expired preview URL", async ({ page }) => {
  await openFixture(page, multipage);
  const preview = page.getByRole("img", { name: "Prévia da página 1" });
  await expect.poll(() => preview.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
  const { promise, resolve } = Promise.withResolvers<void>();
  await page.route("**/preview", async (route) => {
    await promise;
    await route.continue();
  });
  const select = page.getByLabel("Página", { exact: true });
  const secondPreview = page.waitForRequest("**/pages/1/preview");
  await select.selectOption("1");
  await secondPreview;
  await select.selectOption("0");
  await expect(page.getByText("Carregando prévia…")).toBeVisible();
  await expect(preview).toHaveCount(0);
  resolve();
  await expect.poll(() => preview.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
});

test("keeps keyboard focus and panel order on mobile and rejects invalid pending bounds", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const source = await openFixture(page);
  await expect(page.getByRole("heading", { name: "quatro-logos.pdf" })).toBeFocused();
  await page.getByRole("button", { name: "Selecionar região 4 na prévia" }).focus();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Região 1", exact: true })).toBeFocused();

  const left = page.getByRole("spinbutton", { name: "Esquerda" });
  await left.fill("200");
  const process = page.getByRole("button", { name: "Processar seleção" });
  let jobRequests = 0;
  page.on("request", (request) => { if (request.url().endsWith("/jobs")) jobRequests++; });
  await process.click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Preencha os limites entre 0 e 100");
  expect(jobRequests).toBe(0);

  await left.fill(String(Math.max(0, source.selection.regions[0].bbox[0] - 0.005) * 100));
  await left.press("Enter");
  await expect(left).toBeFocused();
  await expect(page.getByText("Os limites serão aplicados ao salvar ou processar.")).toHaveCount(0);

  await page.getByRole("button", { name: "Descartar arquivo" }).click();
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeFocused();
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
});

test("shows the 64-region limit before creating a job", async ({ page }) => {
  await openFixture(page, fixture(17));
  await expect(page.getByText("68 candidatas detectadas · 68 selecionadas")).toBeVisible();
  const process = page.getByRole("button", { name: "Processar seleção" });
  const limit = page.getByText("Selecione até 64 regiões por processamento.");
  await expect(process).toBeDisabled();
  await expect(limit).toBeVisible();
  for (let number = 1; number <= 4; number++) {
    await page.getByRole("checkbox", { name: `Processar região ${number}`, exact: true }).uncheck();
  }
  await expect(limit).toHaveCount(0);
  await expect(process).toBeEnabled();
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
});
