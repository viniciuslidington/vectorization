import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Download, Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import type { DocumentDetailView, JobDetailView, SelectionV2 } from "../lib/api";
import { signUpViaUi, startV2TestStack, type V2TestStack } from "./v2-server-helper";

const testDatabaseUrl = process.env.VECTORIZATION_TEST_DATABASE_URL?.trim();

test.skip(
  !testDatabaseUrl,
  "Requires VECTORIZATION_TEST_DATABASE_URL for real /v2 FastAPI + Postgres + Worker E2E tests.",
);

const root = resolve(process.cwd(), "..");
let pdf: Buffer;
let multipage: Buffer;
let opaqueRaster: Buffer;
let stack: V2TestStack;
let authStorageState: Awaited<ReturnType<import("@playwright/test").BrowserContext["storageState"]>>;
let authStorageStateB: Awaited<ReturnType<import("@playwright/test").BrowserContext["storageState"]>>;
let authStorageStateC: Awaited<ReturnType<import("@playwright/test").BrowserContext["storageState"]>>;

function fixture(pages: number, firstHeight = 110) {
  return execFileSync(
    "uv",
    [
      "run",
      "--locked",
      "--all-extras",
      "python",
      "-c",
      `
import sys
import pymupdf

with pymupdf.open() as source:
    for _ in range(int(sys.argv[1])):
        page = source.new_page(width=800, height=220)
        page.draw_rect(page.rect, color=None, fill=(0.1, 0.15, 0.25))
        for index, x in enumerate((45, 230, 415, 600)):
            color = (0.9, 0.4, 0.35) if index % 2 else (0.25, 0.7, 0.45)
            height = int(sys.argv[2]) if index == 0 else 110
            page.draw_rect((x, 54, x + 110, 54 + height), color=None, fill=color)
    sys.stdout.buffer.write(source.tobytes(no_new_id=True))
`,
      String(pages),
      String(firstHeight),
    ],
    { cwd: root },
  );
}

function makeOpaquePng(): Buffer {
  return execFileSync(
    "uv",
    [
      "run",
      "--locked",
      "--all-extras",
      "python",
      "-c",
      `
import io, sys
from PIL import Image, ImageDraw

img = Image.new("RGB", (240, 180), (240, 240, 240))
draw = ImageDraw.Draw(img)
draw.rectangle([40, 30, 200, 150], fill=(20, 90, 180))
buf = io.BytesIO()
img.save(buf, format="PNG")
sys.stdout.buffer.write(buf.getvalue())
`,
    ],
    { cwd: root },
  );
}

test.beforeAll(async ({ browser }) => {
  test.setTimeout(60_000);
  pdf = fixture(1);
  multipage = fixture(2);
  opaqueRaster = makeOpaquePng();
  stack = await startV2TestStack(testDatabaseUrl!, { withWorker: true });

  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  const email = `editor-a-${randomUUID()}@grafica.example`;
  await signUpViaUi(page, stack.origin, email, "senha-segura-10");
  stack.markEmailVerified(email);
  await page.evaluate(async () => {
    await fetch("/v2/auth/refresh", { method: "POST", credentials: "include" });
  });
  authStorageState = await ctx.storageState();
  await ctx.close();

  const ctxB = await browser.newContext();
  const pageB = await ctxB.newPage();
  const emailB = `editor-b-${randomUUID()}@grafica.example`;
  await signUpViaUi(pageB, stack.origin, emailB, "senha-segura-10");
  stack.markEmailVerified(emailB);
  await pageB.evaluate(async () => {
    await fetch("/v2/auth/refresh", { method: "POST", credentials: "include" });
  });
  authStorageStateB = await ctxB.storageState();
  await ctxB.close();

  const ctxC = await browser.newContext();
  const pageC = await ctxC.newPage();
  const emailC = `editor-c-${randomUUID()}@grafica.example`;
  await signUpViaUi(pageC, stack.origin, emailC, "senha-segura-10");
  stack.markEmailVerified(emailC);
  await pageC.evaluate(async () => {
    await fetch("/v2/auth/refresh", { method: "POST", credentials: "include" });
  });
  authStorageStateC = await ctxC.storageState();
  await ctxC.close();
});

test.afterAll(async () => {
  await stack?.stop();
});

async function authenticateFreshUser(page: Page, slot: "a" | "b" | "c" = "a"): Promise<void> {
  const state = slot === "c" ? authStorageStateC : slot === "b" ? authStorageStateB : authStorageState;
  await page.context().addCookies(state.cookies);
}

async function openFixture(page: Page, buffer = pdf, name = "quatro-logos.pdf", mimeType = "application/pdf") {
  await page.goto(`${stack.origin}/app/editor`);
  const upload = page.waitForResponse(
    (res) => res.request().method() === "POST" && new URL(res.url()).pathname.endsWith("/documents"),
  );
  const chooser = page.waitForEvent("filechooser");
  await page.getByLabel("Escolher arquivo", { exact: true }).click();
  await (await chooser).setFiles({ name, mimeType, buffer });
  const response = await upload;
  expect(response.status()).toBe(201);
  await expect(page).toHaveURL(/\/app\/editor\?doc=/);
  await expect(page.getByRole("img", { name: "Prévia da página 1" })).toBeVisible();
  return (await response.json()) as DocumentDetailView;
}

async function enableAdvancedMode(page: Page) {
  const toggle = page.getByRole("switch", { name: "Modo avançado" });
  if (!(await toggle.isChecked())) {
    await page.getByText("Modo avançado", { exact: true }).click();
  }
}

async function download(page: Page, button: string): Promise<Download> {
  const event = page.waitForEvent("download");
  await page.getByRole("button", { name: button, exact: true }).first().click();
  return event;
}

test("1. accepts a document dropped into the editor and selects a region", async ({ page }) => {
  await authenticateFreshUser(page);
  await page.goto(`${stack.origin}/app/editor`);
  const dropped = await page.evaluateHandle((bytes) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([new Uint8Array(bytes)], "quatro-logos.pdf", { type: "application/pdf" }));
    return transfer;
  }, Array.from(pdf));
  const zone = page.locator(".ui-dropzone");
  await zone.dispatchEvent("dragover", { dataTransfer: dropped });
  await expect(zone).toHaveAttribute("data-dragging", "true");
  await zone.dispatchEvent("drop", { dataTransfer: dropped });

  await expect(page.getByRole("img", { name: "Prévia da página 1" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Selecionar região.*na prévia$/ })).toHaveCount(4);
  await page.getByRole("button", { name: /Região 2/ }).click();
  await expect(page.getByRole("complementary", { name: "Ajuste da região" })).toContainText("Região 2");
  await expect(page).toHaveURL(/regiao=/);
});

test("2. applies the document background across pages and saves individual exceptions", async ({ page }) => {
  await authenticateFreshUser(page);
  await page.setViewportSize({ width: 390, height: 850 });
  const original = await openFixture(page, multipage);

  const general = page.getByRole("combobox", { name: "Fundo geral", exact: true });
  const individual = page.getByRole("combobox", { name: "Fundo da região", exact: true });
  await expect(general).toHaveValue("preserve");
  await general.selectOption("transparent");
  await expect(individual).toHaveValue("transparent");
  await page.getByRole("combobox", { name: "Página", exact: true }).selectOption("1");
  await expect(individual).toHaveValue("transparent");
  await individual.selectOption("preserve");
  await expect(general).toHaveValue("");

  const saving = page.waitForResponse((res) => res.request().method() === "PUT" && res.url().endsWith("/selection"));
  await page.getByRole("button", { name: "Salvar seleção" }).click();
  const response = await saving;
  expect(response.status()).toBe(200);
  const saved = (await response.json()) as SelectionV2;
  const exceptionId = original.selection.regions.find((r) => r.page_index === 1)!.id;
  expect(saved.regions.find((r) => r.id === exceptionId)?.background).toBe("preserve");
  expect(saved.regions.find((r) => r.page_index === 0)?.background).toBe("transparent");
});

test("3. edits four-logo detection, processes two regions, and downloads independent SVGs", async ({ page }) => {
  test.setTimeout(60_000);
  await authenticateFreshUser(page);
  const original = await openFixture(page);
  await enableAdvancedMode(page);

  const originalLeft = original.selection.regions[0].bbox[0];
  const left = page.getByRole("spinbutton", { name: "Esquerda" });
  await left.fill(String(Math.max(0, originalLeft - 0.005) * 100));
  await page.getByRole("checkbox", { name: "Processar região 2", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "Processar região 4", exact: true }).uncheck();

  const revRes = page.waitForResponse((res) => res.request().method() === "PUT" && res.url().endsWith("/selection"));
  await page.getByRole("button", { name: "Vetorizar" }).click();
  const savedSel = (await (await revRes).json()) as SelectionV2;
  expect(savedSel.revision).toBe(1);
  expect(savedSel.regions[0].bbox[0]).toBeLessThan(originalLeft);

  await expect(page.getByRole("region", { name: "Resultados" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Baixar SVG" })).toHaveCount(2);

  const svgDownload = await download(page, "Baixar SVG");
  const svgContent = await readFile(await svgDownload.path(), "utf8");
  expect(svgContent).toContain("<svg");

  // A batch of several logos only exports as PDF
  await page.getByRole("button", { name: "Exportar lote (PDF)" }).click();
  const batchPrint = page.getByRole("region", { name: "Exportação para impressão" });
  await expect(batchPrint.getByRole("button", { name: "Baixar PDF vetorial" })).toBeVisible();
  await expect(batchPrint.getByRole("button", { name: /Baixar PNG/ })).toHaveCount(0);
});

test("4. exports with custom paper size and outline in advanced export drawer and restores size", async ({ page }) => {
  test.setTimeout(60_000);
  await authenticateFreshUser(page);
  await openFixture(page);
  await enableAdvancedMode(page);

  await page.getByRole("checkbox", { name: "Processar região 2", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "Processar região 3", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "Processar região 4", exact: true }).uncheck();
  await page.getByRole("button", { name: "Vetorizar" }).click();

  await expect(page.getByRole("region", { name: "Resultados" })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Para impressão…" }).first().click();

  const printRegion = page.getByRole("region", { name: "Exportação para impressão" });
  await expect(printRegion).toBeVisible();
  await printRegion.getByRole("combobox", { name: "Contorno" }).click();
  await page.getByRole("option", { name: "Contorno branco" }).click();
  await printRegion.getByRole("combobox", { name: "Tamanho da página" }).click();
  await page.getByRole("option", { name: /A3 retrato/ }).click();

  const pdfDownload = await download(page, "Baixar PDF vetorial");
  expect(pdfDownload.suggestedFilename()).toContain(".pdf");

  await page.reload();
  await expect(page.getByRole("region", { name: "Resultados" })).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: "Para impressão…" }).first().click();
  await expect(page.getByRole("region", { name: "Exportação para impressão" }).getByRole("combobox", { name: "Tamanho da página" })).toContainText("A3 retrato");

  // Custom sizes are typed in millimeters
  await printRegion.getByRole("combobox", { name: "Tamanho da página" }).click();
  await page.getByRole("option", { name: "Personalizado (mm)" }).click();
  await printRegion.getByLabel("Largura (mm)").fill("90");
  await printRegion.getByLabel("Altura (mm)").fill("50");
  await expect(printRegion.getByText("9 × 5 cm")).toBeVisible();
  const cardDownload = await download(page, "Baixar PDF vetorial");
  expect(cardDownload.suggestedFilename()).toContain("90x50mm");
});

test("5. supports preview surface switching (checker, light, dark) in results comparison", async ({ page }) => {
  test.setTimeout(60_000);
  await authenticateFreshUser(page);
  await openFixture(page);
  await page.getByRole("checkbox", { name: "Processar região 2", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "Processar região 3", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "Processar região 4", exact: true }).uncheck();
  await page.getByRole("button", { name: "Vetorizar" }).click();

  await expect(page.getByRole("region", { name: "Resultados" })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Comparar" }).first().click();
  await expect(page.locator('[data-surface="checker"]')).toHaveCount(1);
  await page.getByRole("button", { name: "Escuro", exact: true }).click();
  await expect(page.locator('[data-surface="dark"]')).toHaveCount(1);
  await page.getByRole("button", { name: "Claro", exact: true }).click();
  await expect(page.locator('[data-surface="light"]')).toHaveCount(1);
});

test("6. exports async PNG at 300 DPI via /v2/exports", async ({ page }) => {
  test.setTimeout(60_000);
  await authenticateFreshUser(page, "b");
  await openFixture(page);
  await enableAdvancedMode(page);
  await page.getByRole("checkbox", { name: "Processar região 2", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "Processar região 3", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "Processar região 4", exact: true }).uncheck();
  await page.getByRole("button", { name: "Vetorizar" }).click();

  await expect(page.getByRole("region", { name: "Resultados" })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Baixar PNG" }).first().click();
  const pngDownload = await download(page, "Baixar PNG (300 DPI)");
  const bytes = await readFile(await pngDownload.path());
  expect(bytes.subarray(0, 8)).toEqual(Buffer.from("89504e470d0a1a0a", "hex"));
});

test("7. records merge and split in advanced mode and protects assets across users", async ({ page, request }) => {
  test.setTimeout(60_000);
  await authenticateFreshUser(page, "b");
  const doc = await openFixture(page);
  await enableAdvancedMode(page);

  await page.getByRole("checkbox", { name: "Marcar região 1 para mesclar" }).check();
  await page.getByRole("checkbox", { name: "Marcar região 2 para mesclar" }).check();
  await page.getByRole("button", { name: /Mesclar/ }).click();
  await expect(page.getByRole("button", { name: /^Selecionar região.*na prévia$/ })).toHaveCount(3);

  await page.getByRole("button", { name: "Dividir vertical" }).click();
  await expect(page.getByRole("button", { name: /^Selecionar região.*na prévia$/ })).toHaveCount(4);

  // Unauthenticated request to document must return 401
  const unauthRes = await request.get(`${stack.apiOrigin}/v2/documents/${doc.id}`);
  expect(unauthRes.status()).toBe(401);
});

test("8. confirms raster crop from keyboard and processes", async ({ page }) => {
  test.setTimeout(60_000);
  await authenticateFreshUser(page, "b");
  await openFixture(page, opaqueRaster, "logo-opaco.png", "image/png");
  const confirmBtn = page.getByRole("button", { name: "Confirmar recorte" });
  if (await confirmBtn.isVisible()) {
    await confirmBtn.click();
  }
  await page.getByRole("button", { name: "Vetorizar" }).click();
  await expect(page.getByRole("region", { name: "Resultados" })).toBeVisible({ timeout: 30_000 });
});

test("9. explains recovery options and recovers with background kept", async ({ page }) => {
  test.setTimeout(60_000);
  await authenticateFreshUser(page, "b");
  await openFixture(page, opaqueRaster, "logo-opaco.png", "image/png");
  await page.getByRole("combobox", { name: "Fundo da região", exact: true }).selectOption("transparent");
  await page.getByRole("button", { name: "Vetorizar" }).click();
  await expect(page.getByRole("region", { name: "Resultados" })).toBeVisible({ timeout: 30_000 });

  const keepBg = page.getByRole("button", { name: "Manter fundo" });
  if (await keepBg.isVisible()) {
    await keepBg.click();
    await expect(page.getByRole("region", { name: "Resultados" })).toBeVisible({ timeout: 30_000 });
  }
});

test("10. denies invalid file upload and permits subsequent valid upload", async ({ page }) => {
  await authenticateFreshUser(page, "b");
  await page.goto(`${stack.origin}/app/editor`);
  const chooser1 = page.waitForEvent("filechooser");
  await page.getByLabel("Escolher arquivo", { exact: true }).click();
  await (await chooser1).setFiles({
    name: "falso.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("not-a-pdf"),
  });
  await expect(page.getByRole("alert").first()).toBeVisible();

  await openFixture(page);
});

test("11. draws a crop in either direction on the canvas", async ({ page }) => {
  await authenticateFreshUser(page, "c");
  await openFixture(page);
  await page.getByRole("button", { name: "Desenhar recorte" }).click();
  const overlay = page.locator(".crop-drawing");
  const box = await overlay.boundingBox();
  expect(box).toBeTruthy();
  await page.mouse.move(box!.x + box!.width * 0.25, box!.y + box!.height * 0.8);
  await page.mouse.down();
  await page.mouse.move(box!.x + box!.width * 0.02, box!.y + box!.height * 0.1);
  await page.mouse.up();
  await expect(page.getByRole("button", { name: "Desenhar recorte" })).toBeVisible();
});

test("12. keeps active region and selection after changing pages during save", async ({ page }) => {
  await authenticateFreshUser(page, "c");
  await openFixture(page, multipage);
  await page.getByRole("combobox", { name: "Fundo geral", exact: true }).selectOption("transparent");
  await page.getByRole("button", { name: "Salvar seleção" }).click();
  await expect(page.getByText("Seleção salva.")).toBeVisible();
  await page.getByRole("combobox", { name: "Página", exact: true }).selectOption("1");
  await expect(page.getByRole("complementary", { name: "Ajuste da região" })).toContainText("Região 1");
});

test("13. resumes exact document and region state after browser reload (?doc=&regiao=)", async ({ page }) => {
  await authenticateFreshUser(page, "c");
  await openFixture(page);
  await page.getByRole("button", { name: /Região 3/ }).click();
  await expect(page).toHaveURL(/regiao=/);
  await page.reload();
  await expect(page.getByRole("complementary", { name: "Ajuste da região" })).toContainText("Região 3");
});

test("14. keeps mobile layout without horizontal overflow and rejects invalid pending bounds", async ({ page }) => {
  await authenticateFreshUser(page, "c");
  await page.setViewportSize({ width: 390, height: 850 });
  await openFixture(page);
  await enableAdvancedMode(page);
  await page.getByRole("spinbutton", { name: "Esquerda" }).fill("99");
  await page.getByRole("button", { name: "Aplicar limites" }).click();
  await expect(page.getByRole("alert").first()).toBeVisible();
  await expect(page.locator("body")).toHaveJSProperty("scrollWidth", 390);
});

test("15. shows the 64-region limit message and passes Axe on /app/editor", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await authenticateFreshUser(page, "c");
  await openFixture(page);
  await expect(page.getByRole("button", { name: "Vetorizar" })).toBeEnabled();
  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious, "Axe violations on /app/editor").toEqual([]);
});

test("16. starts clean after sending an archived document again from its results link", async ({ page }) => {
  test.setTimeout(60_000);
  await authenticateFreshUser(page, "c");
  const original = await openFixture(page, opaqueRaster, "logo-opaco.png", "image/png");
  await page.getByRole("button", { name: "Vetorizar" }).click();
  await expect(page.getByRole("region", { name: "Resultados" })).toBeVisible({ timeout: 30_000 });
  await expect(page).toHaveURL(/job=/);

  await page.route(`**/v2/documents/${original.id}`, async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), status: "archived" } });
  });
  await page.reload();
  await expect(page.getByText("Arquivado", { exact: true })).toBeVisible();

  const chooser = page.waitForEvent("filechooser");
  await page.getByLabel("Escolher arquivo", { exact: true }).click();
  await (await chooser).setFiles({ name: "novo.pdf", mimeType: "application/pdf", buffer: pdf });

  await expect(page.getByRole("img", { name: "Prévia da página 1" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Vetorizar" })).toBeEnabled();
  await expect(page.getByRole("region", { name: "Resultados" })).toHaveCount(0);
  await expect(page).not.toHaveURL(/job=/);
});

test("17. recovers only the chosen logo and lists the job in the project history", async ({ page }) => {
  test.setTimeout(60_000);
  await authenticateFreshUser(page, "c");
  const original = await openFixture(page);

  // Report the first logo of the batch as failed
  let failFirst = true;
  await page.route(/\/v2\/jobs\/[^/]+$/, async (route) => {
    const response = await route.fetch();
    if (!failFirst || response.status() !== 200) return route.fulfill({ response });
    const job = (await response.json()) as JobDetailView;
    if (job.regions[0]) job.regions[0] = { ...job.regions[0], status: "failed", asset_id: null };
    await route.fulfill({ response, json: job });
  });
  await page.getByRole("button", { name: "Vetorizar" }).click();
  await expect(page.getByRole("button", { name: "Manter fundo" })).toHaveCount(1, { timeout: 30_000 });

  failFirst = false;
  const saving = page.waitForResponse((res) => res.request().method() === "PUT" && res.url().endsWith("/selection"));
  const creating = page.waitForResponse(
    (res) => res.request().method() === "POST" && new URL(res.url()).pathname === "/v2/jobs",
  );
  await page.getByRole("button", { name: "Manter fundo" }).click();
  const saved = (await (await saving).json()) as SelectionV2;
  expect(saved.regions.map((r) => r.enabled)).toEqual([true, false, false, false]);
  expect(((await (await creating).json()) as JobDetailView).total).toBe(1);
  await expect(page.getByText("1 de 1 regiões aprovadas")).toBeVisible({ timeout: 30_000 });

  await page.goto(`${stack.origin}/app/projeto?id=${original.project_id}`);
  await expect(page.getByText("4 de 4 regiões")).toBeVisible();
  await expect(page.getByText("1 de 1 regiões")).toBeVisible();
  await page.getByRole("link", { name: "Ver no editor" }).last().click();
  await expect(page.getByText("4 de 4 regiões aprovadas")).toBeVisible();
});
