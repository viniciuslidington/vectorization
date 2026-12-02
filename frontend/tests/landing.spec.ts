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

test("lights up and emits a ripple from the mouse while respecting reduced motion", async ({ page }, testInfo) => {
  await page.goto("/");
  const background = page.locator("canvas.landing-interactive-grid");
  const glow = () => background.evaluate((canvas) => {
    if (!(canvas instanceof HTMLCanvasElement)) throw new Error("Background canvas unavailable");
    const pixels = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height).data;
    let lit = 0;
    let ripple = 0;
    for (let index = 0; index < pixels.length; index += 4) {
      if (pixels[index + 2] < 150 || pixels[index + 3] < 50) continue;
      lit++;
      if (pixels[index + 1] > pixels[index] + 24) ripple++;
    }
    return { lit, ripple };
  });

  await expect.poll(() => background.getAttribute("width")).not.toBeNull();
  const bounds = await background.boundingBox();
  if (!bounds) throw new Error("Background bounds unavailable");
  const x = bounds.x + bounds.width * 0.43;
  const y = bounds.y + bounds.height * 0.76;
  await page.mouse.move(x, y);
  await expect.poll(async () => (await glow()).lit).toBeGreaterThan(10);
  await page.mouse.click(x, y);
  await expect.poll(async () => (await glow()).ripple).toBeGreaterThan(10);
  await page.screenshot({ path: testInfo.outputPath("interactive-background.png"), animations: "disabled" });

  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.mouse.click(x + 30, y);
  await expect.poll(glow).toEqual({ lit: 0, ripple: 0 });
});

test("presents the product on desktop and mobile and opens the local workbench", async ({ page }, testInfo) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Separe seus logos. Exporte em vetor." })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Mesa de vetorização" })).toHaveCount(0);
  const demo = page.getByRole("figure", { name: "Demonstração em 3D da separação de logomarcas" });
  const toggle = demo.getByRole("button", { name: "Separar logos" });
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  const canvas = demo.locator(".vector-scene-canvas");
  await canvas.hover({ position: { x: 40, y: 40 } });
  await expect.poll(() => canvas.evaluate((element) => element.style.getPropertyValue("--tilt-y"))).not.toBe("");
  await page.mouse.move(0, 0);
  await expect.poll(() => canvas.evaluate((element) => element.style.getPropertyValue("--tilt-y"))).toBe("");
  await page.screenshot({ path: testInfo.outputPath("landing-desktop.png"), fullPage: true, animations: "disabled" });

  await page.setViewportSize({ width: 390, height: 844 });
  const access = page.getByRole("button", { name: "Acessar a mesa", exact: true }).first();
  await expect(access).toBeInViewport();
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 390);
  await page.screenshot({ path: testInfo.outputPath("landing-mobile.png"), fullPage: true, animations: "disabled" });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(demo.locator(".vector-tile").first()).toHaveCSS("transition-duration", "0s");
  await toggle.focus();
  await page.keyboard.press("Enter");
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await expect(demo.getByRole("status")).toHaveText("4 regiões no PDF");
  await toggle.click();
  await expect(demo.getByRole("status")).toHaveText("4 SVGs individuais");
  await access.click();
  await expect(page).toHaveURL(/\/mesa$/);
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeEnabled();
});
