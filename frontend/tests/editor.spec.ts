import { expect, test } from "@playwright/test";
import type { Download, Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import type { DocumentView, Job, Selection } from "../lib/api";

const root = resolve(process.cwd(), "..");
let pdf: Buffer;
let multipage: Buffer;

function fixture(pages: number, firstHeight = 110) {
  return execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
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
`, String(pages), String(firstHeight)], { cwd: root });
}

test.beforeAll(() => {
  pdf = fixture(1);
  multipage = fixture(2);
});

async function openFixture(page: Page, buffer = pdf) {
  await page.goto("/mesa");
  const flow = page.getByRole("region", { name: "Etapas da vetorização" });
  await expect(flow.locator('[aria-current="step"]')).toHaveText("1Enviar");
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
  await page.getByRole("button", { name: button, exact: true }).first().click();
  return event;
}

test("accepts a document dropped into the workbench", async ({ page }, testInfo) => {
  await page.goto("/mesa");
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeEnabled();
  const upload = page.getByRole("region", { name: "Enviar documento" });
  await page.screenshot({ path: testInfo.outputPath("mesa-envio.png"), fullPage: true });
  const dropped = await page.evaluateHandle((bytes) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([new Uint8Array(bytes)], "quatro-logos.pdf", { type: "application/pdf" }));
    return transfer;
  }, Array.from(pdf));
  const zone = upload.locator(".empty-card");
  await zone.dispatchEvent("dragover", { dataTransfer: dropped });
  await expect(zone).toHaveAttribute("data-dragging", "true");
  await zone.dispatchEvent("drop", { dataTransfer: dropped });
  await expect(page.getByRole("img", { name: "Prévia da página 1" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Selecionar região.*na prévia$/ })).toHaveCount(4);
  await page.getByRole("button", { name: "Região 2", exact: true }).click();
  await expect(page.getByRole("complementary", { name: "Ajuste da região" })).toContainText("Região 2");
  await page.screenshot({ path: testInfo.outputPath("mesa-ajustes.png"), fullPage: true });
});

test("applies the document background across pages and saves individual exceptions", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 850 });
  const original = await openFixture(page, multipage);
  const general = page.getByLabel("Fundo geral", { exact: true });
  const individual = page.getByRole("combobox", { name: "Fundo da região", exact: true });
  await expect(general).toHaveValue("preserve");
  await general.selectOption("transparent");
  await expect(individual).toHaveValue("transparent");
  await page.getByLabel("Página", { exact: true }).selectOption("1");
  await expect(individual).toHaveValue("transparent");
  await individual.selectOption("preserve");
  await expect(general).toHaveValue("");
  await expect(general.locator("option:checked")).toHaveText("Fundos personalizados");

  const saving = page.waitForResponse((response) => response.request().method() === "PUT" && response.url().endsWith("/selection"));
  await page.getByRole("button", { name: "Salvar seleção" }).click();
  const response = await saving;
  expect(response.status()).toBe(200);
  const saved = await response.json() as Selection;
  const exception = original.selection.regions.find((region) => region.page_index === 1)!.id;
  expect(saved.regions).toEqual(original.selection.regions.map((region) => ({
    ...region,
    background: region.id === exception ? "preserve" : "transparent",
  })));
  await expect(general).toHaveValue("");
  await expect(individual).toHaveValue("preserve");
  await page.getByLabel("Página", { exact: true }).selectOption("0");
  await expect(individual).toHaveValue("transparent");
  await expect(page.locator("body")).toHaveJSProperty("scrollWidth", 390);
});

test("edits the four-logo detection, processes two regions and downloads their independent SVGs", async ({ page }, testInfo) => {
  test.setTimeout(60_000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const original = await openFixture(page);
  const flow = page.getByRole("region", { name: "Etapas da vetorização" });
  await expect(flow.locator('[aria-current="step"]')).toHaveText("2Ajustar");
  const originalLeft = original.selection.regions[0].bbox[0];
  const left = page.getByRole("spinbutton", { name: "Esquerda" });
  expect(await left.evaluate((input) => input.clientHeight)).toBeGreaterThanOrEqual(34);
  await left.fill(String(Math.max(0, originalLeft - 0.005) * 100));
  await expect(page.getByText("Os limites serão aplicados ao salvar ou processar.")).toBeVisible();
  await page.getByRole("checkbox", { name: "Processar região 2", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "Processar região 4", exact: true }).uncheck();
  await page.route(/\/v1\/jobs\/[^/]+$/, async (route) => {
    await route.fulfill({ status: 503, json: { error: { code: "REQUEST_FAILED" } } });
  }, { times: 1 });
  const revisionResponse = page.waitForResponse((response) => response.request().method() === "PUT" && response.url().endsWith("/selection"));
  await page.getByRole("button", { name: "Processar seleção" }).click();
  const selection = await (await revisionResponse).json();
  expect(selection.actor).toBeTruthy();
  expect(selection.revision).toBe(1);
  expect(selection.regions[0].origin_ids).toEqual(original.selection.regions[0].origin_ids);
  expect(selection.regions[0].bbox[0]).toBeLessThan(originalLeft);
  expect(selection.regions[0].bbox.slice(1)).toEqual(original.selection.regions[0].bbox.slice(1));
  const result = page.getByRole("region", { name: "Processamento" });
  const processing = page.getByRole("dialog", { name: "Vetorizando sua seleção" });
  await expect(processing).toBeVisible();
  await expect(processing.getByRole("heading")).toBeFocused();
  await expect(result).toHaveCount(0);
  await processing.getByRole("button", { name: "Retomar consulta" }).waitFor();
  await page.keyboard.press("Escape");
  await expect(processing).toBeHidden();
  const resume = page.getByRole("button", { name: "Ver processamento" });
  await expect(resume).toBeFocused();
  await resume.click();
  const assetResponse = Promise.withResolvers<void>();
  await page.route("**/assets/**", async (route) => {
    await assetResponse.promise;
    await route.continue();
  }, { times: 1 });
  await processing.getByRole("button", { name: "Retomar consulta" }).click();
  await expect(result.getByRole("status")).toHaveText("Concluído · 2 de 2 regiões", { timeout: 20_000 });
  await expect(page).toHaveURL(/\?tela=resultados$/);
  await expect(page.getByRole("main", { name: "Resultados da vetorização" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Processar seleção" })).toHaveCount(0);
  await expect(left).toHaveCount(0);
  await expect(page.locator(".workspace-grid")).toHaveCount(0);
  await expect(processing).toBeHidden();
  await expect(result.getByRole("heading", { name: "Processamento" })).toBeFocused();
  await expect(flow.locator('[aria-current="step"]')).toHaveText("4Baixar");
  await expect(result.getByRole("button", { name: "Exportar com tamanho" })).toHaveCount(2);
  await expect(result.getByRole("button", { name: "Baixar SVG" })).toHaveCount(2);

  const compare = page.getByRole("region", { name: "Comparação do SVG aprovado" });
  const comparisonHeading = compare.getByRole("heading", { name: "Comparação visual" });
  await expect(compare.getByRole("region", { name: "Exportação para impressão" })).toBeVisible();
  await result.getByRole("button", { name: "Comparar" }).first().click();
  await expect(comparisonHeading).toBeFocused();
  await expect(flow.getByRole("status")).toContainText("Escolha o tamanho e o formato");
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
  const exportPanel = compare.getByRole("form", { name: "Exportação em PNG" });
  await expect(exportPanel).toBeHidden();
  const screenExport = compare.getByText("PNG em pixels", { exact: true });
  await screenExport.focus();
  await screenExport.press("Enter");
  await expect(exportPanel).toBeVisible();
  const pngWidth = exportPanel.getByLabel("Largura em px");
  const pngHeight = exportPanel.getByLabel("Altura em px");
  const downloadPng = exportPanel.getByRole("button", { name: "Baixar PNG" });
  const viewBox = await page.evaluate((source) => {
    const root = new DOMParser().parseFromString(source, "image/svg+xml").documentElement;
    return root.getAttribute("viewBox")!.split(" ").map(Number);
  }, await readFile(await svg.path(), "utf8"));
  const ratio = viewBox[2] / viewBox[3];
  await pngWidth.fill("4097");
  await expect(pngWidth).toHaveAttribute("aria-invalid", "true");
  await expect(downloadPng).toBeDisabled();
  await pngWidth.fill("1.5");
  await expect(downloadPng).toBeDisabled();
  await pngWidth.fill("640");
  await expect(pngHeight).toHaveValue(String(Math.round(640 / ratio)));
  await pngHeight.fill("480");
  const width = Math.round(480 * ratio);
  await expect(pngWidth).toHaveValue(String(width));
  const png = await download(page, "Baixar PNG");
  expect(png.suggestedFilename()).toBe(`logo-1-${width}x480.png`);
  const downloadedPng = await readFile(await png.path());
  expect(downloadedPng.subarray(0, 8)).toEqual(Buffer.from("89504e470d0a1a0a", "hex"));
  expect([downloadedPng.readUInt32BE(16), downloadedPng.readUInt32BE(20)]).toEqual([width, 480]);

  const print = compare.getByRole("region", { name: "Exportação para impressão" });
  await expect(print.getByLabel("Tamanho da página")).toHaveValue("a2");
  await print.getByLabel("Resolução do PNG").selectOption("600");
  await expect(print.getByText(/9921 × 14031 px/)).toBeVisible();
  await expect(print.getByRole("button", { name: "Baixar PNG para impressão" })).toBeEnabled();
  await print.getByLabel("Resolução do PNG").selectOption("300");
  expect(await print.getByLabel("Tamanho da página").evaluate((select) => select.clientHeight)).toBeGreaterThanOrEqual(34);
  const printButton = print.getByRole("button", { name: "Baixar PDF vetorial" });
  const failedPrint = Promise.withResolvers<void>();
  await page.route("**/assets/**/print", async (route) => {
    await failedPrint.promise;
    await route.fulfill({ status: 503, json: { error: { code: "PRINT_FAILED" } } });
  }, { times: 1 });
  await printButton.click();
  await expect(print.getByRole("status")).toHaveText("Preparando PDF para impressão…");
  await expect(printButton).toBeDisabled();
  failedPrint.resolve();
  await expect(print.getByRole("alert")).toHaveText("Não foi possível gerar o arquivo para impressão.");
  const pdf = await download(page, "Baixar PDF vetorial");
  await expect(print.getByRole("alert")).toHaveCount(0);
  expect(pdf.suggestedFilename()).toBe("logo-1-420x594mm.pdf");
  execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
import sys
import pymupdf

with pymupdf.open(sys.argv[1]) as document:
    assert len(document) == 1
    page = document[0]
    assert abs(page.rect.width * 25.4 / 72 - 420) < 0.01
    assert abs(page.rect.height * 25.4 / 72 - 594) < 0.01
    assert page.get_drawings() and not page.get_images()
`, await pdf.path()], { cwd: root });

  const sizedSvg = await download(page, "Baixar SVG com tamanho");
  expect(sizedSvg.suggestedFilename()).toBe("logo-1-420x594mm.svg");
  const dimensions = await page.evaluate((source) => {
    const root = new DOMParser().parseFromString(source, "image/svg+xml").documentElement;
    return [root.getAttribute("width"), root.getAttribute("height")];
  }, await readFile(await sizedSvg.path(), "utf8"));
  expect(dimensions).toEqual(["420mm", "594mm"]);

  const batch = result.getByRole("form", { name: "Exportação em lote" });
  const batchSize = batch.getByRole("combobox", { name: "Tamanho do PDF em lote" });
  await expect(batchSize).toHaveValue("a4");
  await batchSize.selectOption("a4-landscape");
  await expect(batchSize.locator("option:checked")).toContainText("29,7 × 21 cm");
  await batchSize.selectOption("custom");
  const batchWidth = batch.getByLabel("Largura em cm");
  await batchWidth.fill("201");
  await expect(batch.getByRole("button", { name: "Baixar tudo em PDF" })).toBeDisabled();
  await batchWidth.fill("35.5");
  await batch.getByLabel("Altura em cm").fill("22");
  const batchPdf = await download(page, "Baixar tudo em PDF");
  expect(batchPdf.suggestedFilename()).toBe("logomarcas.pdf");
  execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
import sys
import pymupdf

with pymupdf.open(sys.argv[1]) as document:
    assert len(document) == 2
    for page in document:
        assert abs(page.rect.width * 25.4 / 72 - 355) < 0.01
        assert abs(page.rect.height * 25.4 / 72 - 220) < 0.01
`, await batchPdf.path()], { cwd: root });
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

  await page.screenshot({ path: testInfo.outputPath("editor-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 850 });
  await result.getByRole("button", { name: "Exportar com tamanho" }).first().click();
  await expect(print.getByRole("heading", { name: "Tamanho para impressão" })).toBeFocused();
  await expect(print.getByLabel("Tamanho da página")).toBeInViewport();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await result.getByRole("button", { name: "Comparar" }).first().click();
  await expect(comparisonHeading).toBeFocused();
  await expect(compare.locator(".asset-frame.crop")).toBeInViewport({ ratio: 0.8 });
  const framePositions = await compare.locator(".asset-frame").evaluateAll((frames) =>
    frames.map((frame) => frame.getBoundingClientRect().left),
  );
  expect(framePositions[0]).toBeLessThan(framePositions[1]);
  await page.screenshot({ path: testInfo.outputPath("editor-mobile.png"), fullPage: true });
  expect(errors).toEqual([]);

  await page.goBack();
  await expect(left).toBeVisible();
  await expect(result).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "quatro-logos.pdf" })).toBeFocused();
  await page.goForward();
  await expect(page).toHaveURL(/\?tela=resultados$/);
  await expect(result.getByRole("button", { name: "Baixar SVG" })).toHaveCount(2);
  const resultsShortcut = page.getByRole("link", { name: "Ir para os resultados" });
  await resultsShortcut.focus();
  await resultsShortcut.press("Enter");
  await expect(page).toHaveURL(/\?tela=resultados#workspace$/);
  await page.getByRole("button", { name: "Voltar aos ajustes" }).click();
  await expect(page).not.toHaveURL(/tela=resultados/);
  await expect(left).toBeVisible();
  await expect.poll(() => page.locator(".canvas-space").evaluate((canvas) => canvas.scrollWidth - canvas.clientWidth)).toBe(0);
  await page.getByLabel("Fundo da região").selectOption("transparent");
  const save = page.getByRole("button", { name: "Salvar seleção" });
  await save.click();
  await expect(save).toBeDisabled();
  await page.getByRole("button", { name: "Ver resultados" }).click();
  const previousSettings = result.getByText(/Os downloads usam os ajustes da última vetorização/);
  await expect(previousSettings).toBeVisible();
  await result.getByRole("button", { name: "Remover resultado" }).click();
  await expect(page).not.toHaveURL(/tela=resultados/);
  await expect(flow.locator('[aria-current="step"]')).toHaveText("2Ajustar");
  await expect(page.getByRole("heading", { name: "quatro-logos.pdf" })).toBeFocused();
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeVisible();
});

test("chooses an independent outline per logo and exports the current preview", async ({ page }) => {
  // The full flow launches multiple real render workers on CI.
  test.setTimeout(60_000);
  let jobStarts = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/jobs")) jobStarts += 1;
  });
  await openFixture(page, fixture(1, 80));
  for (const number of [3, 4]) {
    await page.getByRole("checkbox", { name: `Processar região ${number}`, exact: true }).uncheck();
  }
  await page.getByRole("button", { name: "Processar seleção" }).click();
  const result = page.getByRole("region", { name: "Processamento" });
  await expect(result.getByRole("status")).toHaveText("Concluído · 2 de 2 regiões", { timeout: 20_000 });
  const rows = result.getByRole("listitem");
  const outline = (index: number) => rows.nth(index).getByRole("combobox", { name: /^Adicionar contorno\?/ });
  const compare = page.getByRole("region", { name: "Comparação do SVG aprovado" });
  const sheet = compare.getByRole("figure", { name: "Prévia da página para impressão" });
  const original = await download(page, "Baixar SVG");
  const originalBytes = await readFile(await original.path());
  expect(original.suggestedFilename()).toBe("logo-1.svg");
  await expect(outline(0)).toHaveValue("none");
  await expect(outline(1)).toHaveValue("none");
  const black = compare.getByRole("img", { name: "SVG com contorno preto" });
  await outline(0).selectOption("black");
  await expect(black).toBeVisible();
  await outline(1).selectOption("white");
  await rows.nth(1).getByRole("button", { name: "Comparar" }).click();
  const white = compare.getByRole("img", { name: "SVG com contorno branco" });
  await expect(white).toBeVisible();
  await expect(sheet.locator("img")).toHaveAttribute("src", (await white.getAttribute("src"))!);
  const whiteEvent = page.waitForEvent("download");
  await rows.nth(1).getByRole("button", { name: "Baixar SVG" }).click();
  expect((await whiteEvent).suggestedFilename()).toBe("logo-2-contorno-branco.svg");
  await rows.nth(0).getByRole("button", { name: "Comparar" }).click();
  await expect(black).toBeVisible();
  await expect(outline(0)).toHaveValue("black");
  await expect(outline(1)).toHaveValue("white");

  const whiteStarted = Promise.withResolvers<void>();
  const releaseWhite = Promise.withResolvers<void>();
  const whiteServed = Promise.withResolvers<void>();
  await page.route((url) => url.searchParams.get("outline") === "white", async (route) => {
    const response = await route.fetch();
    whiteStarted.resolve();
    await releaseWhite.promise;
    // The editor may have cancelled this request before the late response arrives.
    await route.fulfill({ response }).catch(() => {});
    whiteServed.resolve();
  }, { times: 1 });
  const waitingForSlot = page.waitForResponse((response) =>
    response.status() === 409 && new URL(response.url()).searchParams.get("outline") === "black");
  await page.route((url) => url.searchParams.get("outline") === "black", async (route) => {
    await route.fulfill({ status: 409, json: { error: { code: "CAPACITY" } } });
  }, { times: 1 });
  await outline(0).selectOption("white");
  await whiteStarted.promise;
  await expect(compare.getByText("Carregando SVG…")).toBeVisible();
  await expect(compare.getByRole("button", { name: "Baixar PDF vetorial" })).toBeDisabled();
  await expect(rows.nth(0).getByRole("button", { name: "Baixar SVG" })).toBeDisabled();
  await outline(0).selectOption("black");
  await waitingForSlot;
  await expect(black).toBeVisible();
  releaseWhite.resolve();
  await whiteServed.promise;
  await expect(black).toBeVisible();
  await expect(white).toHaveCount(0);
  await expect(sheet.locator("img")).toHaveAttribute("src", (await black.getAttribute("src"))!);

  await compare.getByText("PNG em pixels", { exact: true }).click();
  const blackSvg = await download(page, "Baixar SVG");
  expect(blackSvg.suggestedFilename()).toBe("logo-1-contorno-preto.svg");
  const svg = await readFile(await blackSvg.path(), "utf8");
  const [, , width, height] = svg.match(/viewBox="([^"]+)"/)![1].split(/\s+/).map(Number);
  await compare.getByLabel("Largura em px").fill("400");
  const pngHeight = Math.round(400 * height / width);
  await expect(compare.getByLabel("Altura em px")).toHaveValue(String(pngHeight));
  const png = await download(page, "Baixar PNG");
  expect(png.suggestedFilename()).toBe(`logo-1-400x${pngHeight}-contorno-preto.png`);
  execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
import sys
from PIL import Image
with Image.open(sys.argv[1]) as image:
    assert image.size == (400, int(sys.argv[2]))
    assert image.getpixel((200, 3)) == (0, 0, 0, 255)
    assert image.getpixel((0, 0))[3] == 0
`, await png.path(), String(pngHeight)], { cwd: root });
  const print = compare.getByRole("region", { name: "Exportação para impressão" });
  const posted = page.waitForRequest((request) => request.url().endsWith("/print"));
  const pdfDownload = await download(page, "Baixar PDF vetorial");
  expect(pdfDownload.suggestedFilename()).toBe("logo-1-420x594mm-contorno-preto.pdf");
  expect((await posted).postDataJSON().outline).toBe("black");
  await expect(print.getByRole("button", { name: "Baixar PDF vetorial" })).toBeEnabled();

  await page.route((url) => url.searchParams.get("outline") === "white", async (route) => {
    await route.fulfill({ status: 503, json: { error: { code: "OUTLINE_FAILED" } } });
  }, { times: 1 });
  await outline(0).selectOption("white");
  await expect(compare.getByRole("alert")).toContainText("Não foi possível preparar o contorno");
  await expect(outline(0)).toHaveValue("white");
  await compare.getByRole("button", { name: "Tentar novamente" }).click();
  await expect(white).toBeVisible();
  await outline(0).selectOption("none");
  await expect(compare.getByRole("img", { name: "SVG aprovado" })).toBeVisible();
  const restored = await download(page, "Baixar SVG");
  expect(restored.suggestedFilename()).toBe("logo-1.svg");
  expect(await readFile(await restored.path())).toEqual(originalBytes);
  expect(jobStarts).toBe(1);

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(outline(1)).toBeVisible();
  expect(await page.locator("html").evaluate((html) => html.scrollWidth)).toBe(390);
  await outline(1).focus();
  await expect(outline(1)).toBeFocused();
  await rows.nth(1).getByRole("button", { name: "Comparar" }).click();
  await expect(white).toBeVisible();
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
});

test("exports additional paper sizes and restores the saved size after reload", async ({ page }) => {
  test.setTimeout(60_000);

  async function openPrintExport() {
    await openFixture(page);
    for (const number of [2, 3, 4]) {
      await page.getByRole("checkbox", { name: `Processar região ${number}`, exact: true }).uncheck();
    }
    await page.getByRole("button", { name: "Processar seleção" }).click();
    const result = page.getByRole("region", { name: "Processamento" });
    await expect(result.getByRole("status")).toHaveText("Concluído · 1 de 1 regiões", { timeout: 20_000 });
    await result.getByRole("button", { name: "Exportar com tamanho" }).click();
    return page.getByRole("region", { name: "Exportação para impressão" });
  }

  const print = await openPrintExport();
  const paper = print.getByLabel("Tamanho da página");
  const preview = print.getByRole("figure", { name: "Prévia da página para impressão" });
  const save = print.getByRole("button", { name: "Salvar como padrão" });
  const status = print.getByText(/Padrão salvo neste navegador/);
  await expect(paper).toHaveValue("a2");
  await expect(paper.locator("option")).toHaveCount(15);
  await paper.selectOption("a4-landscape");
  await expect(preview).toContainText("29,7 × 21 cm");
  const a4 = await download(page, "Baixar SVG com tamanho");
  expect(a4.suggestedFilename()).toBe("logo-1-297x210mm.svg");
  const a4Svg = await readFile(await a4.path(), "utf8");
  expect(a4Svg).toContain('width="297mm"');
  expect(a4Svg).toContain('height="210mm"');

  await paper.selectOption("custom");
  await print.getByLabel("Largura em cm").fill("0");
  await expect(save).toBeDisabled();
  await print.getByLabel("Largura em cm").fill("100");
  await print.getByLabel("Altura em cm").fill("100");
  await expect(preview).toContainText("100 × 100 cm");
  await save.click();
  await expect(status).toHaveText("Padrão salvo neste navegador · 100 × 100 cm");
  await expect(save).toBeDisabled();
  await paper.selectOption("a3");
  await expect(preview).toContainText("29,7 × 42 cm");
  await expect(status).toContainText("100 × 100 cm");
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeVisible();

  const reopened = await openPrintExport();
  await expect(reopened.getByLabel("Tamanho da página")).toHaveValue("custom");
  await expect(reopened.getByLabel("Largura em cm")).toHaveValue("100");
  await expect(reopened.getByLabel("Altura em cm")).toHaveValue("100");
  const square = await download(page, "Baixar SVG com tamanho");
  expect(square.suggestedFilename()).toBe("logo-1-1000x1000mm.svg");
  const squareSvg = await readFile(await square.path(), "utf8");
  expect(squareSvg).toContain('width="1000mm"');
  expect(squareSvg).toContain('height="1000mm"');
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(reopened.getByRole("button", { name: "Salvar como padrão" })).toBeVisible();
  expect(await page.locator("html").evaluate((html) => html.scrollWidth)).toBe(390);
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
});

test("preserves the transparent center of an approved logo when exporting PNG", async ({ page }) => {
  const ring = execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
import sys
from PIL import Image, ImageDraw

image = Image.new("RGBA", (120, 120))
draw = ImageDraw.Draw(image)
draw.rectangle((24, 24, 95, 95), fill="#435698")
draw.rectangle((45, 45, 74, 74), fill=(0, 0, 0, 0))
image.save(sys.stdout.buffer, format="PNG")
`], { cwd: root });
  await page.goto("/mesa");
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeEnabled();
  await page.getByLabel("Escolher arquivo", { exact: true }).setInputFiles({
    name: "anel.png", mimeType: "image/png", buffer: ring,
  });
  await page.getByRole("button", { name: "Processar seleção" }).click();
  const result = page.getByRole("region", { name: "Processamento" });
  await expect(result.getByRole("status")).toHaveText("Concluído · 1 de 1 regiões");
  await result.getByRole("button", { name: "Exportar com tamanho" }).click();
  const compare = page.getByRole("region", { name: "Comparação do SVG aprovado" });
  const print = compare.getByRole("region", { name: "Exportação para impressão" });
  await expect(print.getByRole("heading", { name: "Tamanho para impressão" })).toBeFocused();
  await compare.getByLabel("Fundo da prévia").selectOption("dark");
  await compare.getByText("PNG em pixels", { exact: true }).click();
  await compare.getByLabel("Largura em px").fill("256");
  const png = await download(page, "Baixar PNG");
  execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
import sys
from PIL import Image

with Image.open(sys.argv[1]) as png:
    assert png.size == (256, 256)
    assert png.convert("RGBA").getpixel((128, 128))[3] == 0
    assert png.convert("RGBA").getpixel((64, 128)) == (67, 86, 152, 255)
`, await png.path()], { cwd: root });
  const outline = result.getByRole("combobox", { name: /^Adicionar contorno\?/ });
  await outline.selectOption("white");
  await expect(compare.getByRole("img", { name: "SVG com contorno branco" })).toBeVisible();
  const outlined = await download(page, "Baixar PNG");
  expect(outlined.suggestedFilename()).toBe("logo-1-256x256-contorno-branco.png");
  execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
import sys
from PIL import Image

with Image.open(sys.argv[1]) as png:
    assert png.size == (256, 256)
    edge = [png.getpixel((128, y)) for y in range(16)]
    assert (255, 255, 255, 255) in edge, edge
    assert png.getpixel((0, 0))[3] == 0
    assert png.getpixel((128, 128))[3] == 0
    assert png.getpixel((64, 128)) == (67, 86, 152, 255)
`, await outlined.path()], { cwd: root });
  await outline.selectOption("none");
  await expect(compare.getByRole("img", { name: "SVG aprovado" })).toBeVisible();
  await print.getByLabel("Tamanho da página").selectOption("a2-landscape");
  const sheet = print.getByRole("figure", { name: "Prévia da página para impressão" });
  await expect(sheet).toContainText("59,4 × 42 cm");
  await print.getByLabel("Tamanho da página").selectOption("custom");
  await expect(print.getByLabel("Largura em cm")).toHaveValue("40");
  await expect(print.getByLabel("Altura em cm")).toHaveValue("60");
  await print.getByLabel("Largura em cm").fill("35");
  await expect(sheet).toContainText("35 × 60 cm");
  await print.getByLabel("Largura em cm").fill("40");
  const margin = print.getByLabel("Margem em cm");
  await margin.fill("20");
  await expect(print.getByRole("button", { name: "Baixar PDF vetorial" })).toBeDisabled();
  await margin.fill("1");
  await expect(sheet).toContainText("40 × 60 cm");
  await expect(sheet).toContainText("Margem de 1 cm em cada lado");
  await expect(sheet.locator(".print-sheet-content")).toHaveAttribute("data-margin", "true");
  const inset = await sheet.locator(".print-sheet-content").evaluate((content: HTMLElement) => ({
    top: Number.parseFloat(content.style.top),
    left: Number.parseFloat(content.style.left),
  }));
  expect(inset.top).toBeCloseTo(100 / 60);
  expect(inset.left).toBeCloseTo(100 / 40);
  await print.getByLabel("Resolução do PNG").selectOption("150");
  await expect(print.getByText(/2362 × 3543 px/)).toBeVisible();
  await print.getByLabel("Resolução do PNG").selectOption("300");
  const sized = await download(page, "Baixar PNG para impressão");
  expect(sized.suggestedFilename()).toBe("logo-1-400x600mm.png");
  execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
import sys
from PIL import Image

with Image.open(sys.argv[1]) as png:
    assert png.size == (4724, 7087)
    assert all(abs(dpi - 300) < 0.01 for dpi in png.info["dpi"])
    assert png.getpixel((2362, 3544))[3] == 0
    assert png.getpixel((50, 3544))[3] == 0
    assert png.getpixel((1181, 3544)) == (67, 86, 152, 255)
`, await sized.path()], { cwd: root });
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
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
  await expect(page).toHaveURL(/\?tela=resultados$/);
  await expect(results.getByText(/Em revisão/)).toBeVisible();
  await expect(results.getByRole("button", { name: "Baixar SVG" })).toHaveCount(1);

  const outsider = await (await request.post("/v1/workspaces")).json();
  const headers = { Authorization: `Bearer ${outsider.token}` };
  for (const path of [`/v1/documents/${document.id}`, `/v1/jobs/${job.id}`, job.bundle_url, ...job.regions.map((item) => item.asset_url)]) {
    if (path) expect((await request.get(path, { headers })).status()).toBe(404);
  }
  await request.delete("/v1/workspace", { headers });
  await page.getByRole("button", { name: "Voltar aos ajustes" }).click();
  await page.getByRole("button", { name: "Descartar arquivo" }).click();
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
  await page.goto("/mesa?tela=resultados");
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeEnabled();
  await expect(page).not.toHaveURL(/tela=resultados/);
  await expect(results).toHaveCount(0);
});

test("confirms ambiguous raster bounds from the keyboard and exports the result", async ({ page }) => {
  const image = execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
import sys
from PIL import Image, ImageDraw

image = Image.new("RGB", (180, 160), "white")
draw = ImageDraw.Draw(image)
draw.line((0, 0, 179, 159), width=3, fill="black")
draw.line((179, 0, 0, 159), width=3, fill="black")
image.save(sys.stdout.buffer, format="PNG")
`], { cwd: root });
  await page.goto("/mesa");
  const input = page.getByLabel("Escolher arquivo", { exact: true });
  await expect(input).toBeEnabled();
  await input.setInputFiles({
    name: "logo-em-revisao.png", mimeType: "image/png", buffer: image,
  });
  const confirm = page.getByRole("button", { name: "Confirmar recorte" });
  const process = page.getByRole("button", { name: "Processar seleção" });
  await expect(confirm).toBeVisible();
  await expect(process).toBeDisabled();
  await confirm.press("Enter");
  await expect(page.getByText("Traçado raster · Recorte confirmado")).toBeVisible();
  await expect(process).toBeFocused();
  await page.keyboard.press("Enter");
  const result = page.getByRole("heading", { name: "Resultados da vetorização" });
  await expect(result).toBeVisible({ timeout: 15_000 });
  const svg = await download(page, "Baixar SVG");
  expect(svg.suggestedFilename()).toMatch(/\.svg$/);
});

test("explains the boundary review for an opaque image and recovers with its background kept", async ({ page }) => {
  const image = execFileSync("uv", ["run", "--locked", "--all-extras", "python", "-c", `
import sys
from PIL import Image, ImageDraw

image = Image.new("RGB", (160, 120), "white")
ImageDraw.Draw(image).rectangle((42, 31, 114, 88), fill="#435698")
image.save(sys.stdout.buffer, format="PNG")
`], { cwd: root });
  await page.goto("/mesa");
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeEnabled();
  await page.getByLabel("Escolher arquivo", { exact: true }).setInputFiles({
    name: "logo-com-fundo.png", mimeType: "image/png", buffer: image,
  });
  const background = page.getByLabel("Fundo da região");
  await background.selectOption("transparent");
  await expect(background).toHaveAccessibleDescription(/Tenta deixar o fundo transparente/);
  const process = page.getByRole("button", { name: "Processar seleção" });
  await process.click();
  const flow = page.getByRole("region", { name: "Etapas da vetorização" });
  const result = page.getByRole("dialog", { name: "Seu logo precisa de ajuste" });
  const returnToSelection = result.getByRole("button", { name: "Voltar aos ajustes" });
  await expect(returnToSelection).toBeVisible({ timeout: 20_000 });
  await expect(result.getByText("Os limites do logo precisam de revisão.")).toBeVisible();
  await expect(result.getByText(/confira se o recorte inclui o logo inteiro/)).toBeVisible();
  await expect(result.getByText(/tente Manter fundo/)).toBeVisible();
  await expect(result.getByRole("button", { name: "Baixar SVG" })).toHaveCount(0);
  await returnToSelection.click();
  await expect(flow.locator('[aria-current="step"]')).toHaveText("2Ajustar");
  await expect(page.getByRole("heading", { name: "logo-com-fundo.png" })).toBeFocused();
  await expect(process).toBeEnabled();
  await background.selectOption("preserve");
  await expect(background).toHaveAccessibleDescription(/Mantém o fundo que faz parte da região/);
  await process.click();
  await expect(page.getByRole("region", { name: "Processamento" }).getByRole("button", { name: "Baixar SVG" })).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: "Encerrar sessão" }).click();
});

test("denies a mislabeled active document and permits a subsequent valid upload", async ({ page }) => {
  await page.goto("/mesa");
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

test("draws a crop in either direction and enables the edited region", async ({ page }) => {
  const document = await openFixture(page);
  await page.getByRole("checkbox", { name: "Processar região 1", exact: true }).uncheck();
  const preview = page.getByRole("region", { name: "Prévia do documento" });
  await preview.getByRole("button", { name: "Desenhar recorte" }).click();
  await expect(preview.getByRole("status")).toContainText("Arraste de um canto ao outro");
  const frame = await preview.getByRole("img", { name: "Prévia da página 1" }).boundingBox();
  expect(frame).not.toBeNull();
  if (!frame) throw new Error("The page image is unavailable");
  const [left, top, right, bottom] = document.selection.regions[0].bbox;
  const drawn = [left - 0.01, top - 0.01, right + 0.01, bottom + 0.01];
  const startX = frame.x + frame.width * drawn[2];
  const startY = frame.y + frame.height * drawn[3];
  await page.mouse.move(startX, startY);
  await page.mouse.down();
  await page.mouse.move(startX + 2, startY + 2);
  await page.mouse.up();
  await expect(preview.getByRole("alert")).toHaveText("Arraste para desenhar um recorte maior.");
  await expect(page.getByRole("checkbox", { name: "Processar região 1", exact: true })).not.toBeChecked();
  await page.mouse.move(frame.x + frame.width * drawn[2], frame.y + frame.height * drawn[3]);
  await page.mouse.down();
  await page.mouse.move(frame.x + frame.width * drawn[0], frame.y + frame.height * drawn[1], { steps: 8 });
  await page.mouse.up();
  await expect(preview.getByRole("button", { name: "Desenhar recorte" })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "Processar região 1", exact: true })).toBeChecked();
  const saved = page.waitForResponse((response) => response.request().method() === "PUT" && response.url().endsWith("/selection"));
  await page.getByRole("button", { name: "Salvar seleção" }).click();
  const response = await saved;
  expect(response.status()).toBe(200);
  const selection = await response.json();
  selection.regions[0].bbox.forEach((value: number, index: number) => expect(value).toBeCloseTo(drawn[index], 2));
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
  await expect(page.getByRole("combobox", { name: "Fundo geral" })).toBeFocused();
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
