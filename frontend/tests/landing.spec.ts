import { expect, test } from "@playwright/test";

test("scrolls gradually to section links and focuses the destination", async ({ page }) => {
  await page.goto("/");
  const samples = await page.evaluateHandle(() => {
    const positions: number[] = [];
    window.addEventListener("scroll", () => positions.push(window.scrollY), { passive: true });
    return positions;
  });
  const how = page.getByRole("link", { name: "Como funciona" });
  await how.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#como-funciona$/);
  await expect(page.getByRole("region", { name: "Do arquivo à exportação" })).toBeFocused();
  const positions = await samples.jsonValue();
  const end = positions.at(-1) ?? 0;
  expect(end).toBeGreaterThan(0);
  expect(positions.some((position) => position > 0 && position < end / 2)).toBe(true);

  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await page.getByRole("link", { name: "Perguntas", exact: true }).click();
  await expect(page).toHaveURL(/#perguntas$/);
  await expect(page.getByRole("region", { name: "Perguntas frequentes" })).toBeInViewport();
});

test("presents the product on desktop and mobile and opens the local workbench", async ({ page }, testInfo) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Extraia logos de PDFs e imagens" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Mesa de vetorização" })).toHaveCount(0);
  const demo = page.getByRole("figure", { name: "Demonstração da separação de logomarcas" });
  const toggle = demo.getByRole("button", { name: "Separar logos" });
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await page.screenshot({ path: testInfo.outputPath("landing-desktop.png"), fullPage: true, animations: "disabled" });

  await page.setViewportSize({ width: 390, height: 844 });
  const access = page.getByRole("button", { name: "Acessar a mesa", exact: true }).first();
  await expect(access).toBeInViewport();
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 390);
  await page.screenshot({ path: testInfo.outputPath("landing-mobile.png"), fullPage: true, animations: "disabled" });
  const menu = page.getByLabel("Menu", { exact: true });
  await menu.click();
  await page.getByRole("link", { name: "Como funciona" }).click();
  await expect(page.getByRole("region", { name: "Do arquivo à exportação" })).toBeFocused();
  await expect(page.getByRole("link", { name: "Como funciona" })).toBeHidden();
  await page.goto("/");
  await page.emulateMedia({ reducedMotion: "reduce" });
  const firstTile = demo.locator(".vector-tile").first();
  await expect(firstTile).toHaveCSS("transition-duration", "0s");
  await expect(firstTile).not.toHaveCSS("transform", "none");
  await toggle.focus();
  await page.keyboard.press("Enter");
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await expect(demo.getByRole("status")).toHaveText("4 regiões no PDF");
  await expect(firstTile).toHaveCSS("transform", "none");
  await toggle.click();
  await expect(demo.getByRole("status")).toHaveText("4 SVGs individuais");
  await access.click();
  await expect(page).toHaveURL(/\/mesa$/);
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeEnabled();
});
