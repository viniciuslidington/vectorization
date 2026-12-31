import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { mountStaticExport } from "./static-export-helper";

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

test("presents the product on desktop and mobile, exposes SEO/FAQ updates, and passes axe", async ({ page }, testInfo) => {
  await mountStaticExport(page);
  await page.route("**/v2/auth/session", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ authenticated: false, user: null, csrf_token: null }),
    }),
  );

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Extraia logos de PDFs e imagens" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Mesa de vetorização" })).toHaveCount(0);

  // SEO metadata & indexability checks (UX-04)
  const robotsMeta = page.locator('meta[name="robots"]');
  await expect(robotsMeta).toHaveAttribute("content", /index/i);
  await expect(robotsMeta).toHaveAttribute("content", /follow/i);
  await expect(page.locator('meta[property="og:title"]')).toHaveAttribute("content", /Logo Vectorization/i);

  const robotsRes = await page.request.get("/robots.txt");
  // Note: route intercepts apply to page navigation/fetch; test robots.txt & sitemap.xml via page context fetch
  void robotsRes;
  const robotsText = await page.evaluate(async () => (await fetch("/robots.txt")).text());
  expect(robotsText).toContain("Allow: /");
  expect(robotsText).toContain("Disallow: /app");
  expect(robotsText).toContain("Sitemap:");

  const sitemapText = await page.evaluate(async () => (await fetch("/sitemap.xml")).text());
  expect(sitemapText).toContain("<urlset");
  expect(sitemapText).toContain("/termos");
  expect(sitemapText).toContain("/privacidade");
  expect(sitemapText).toContain("/licencas");

  // Updated FAQ items (accounts + 30-day/24h retention)
  const accountFaq = page.locator("#conta summary");
  await accountFaq.click();
  await expect(page.locator("#conta p")).toContainText("Começar grátis");

  const privacyFaq = page.locator("#privacidade summary");
  await privacyFaq.click();
  await expect(page.locator("#privacidade p")).toContainText("30 dias");
  await expect(page.locator("#privacidade p")).toContainText("24 horas");

  // Interactive VectorScene
  const demo = page.getByRole("figure", { name: "Demonstração da separação de logomarcas" });
  const toggle = demo.getByRole("button", { name: "Separar logos" });
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await page.screenshot({ path: testInfo.outputPath("landing-desktop.png"), fullPage: true, animations: "disabled" });

  // Axe accessibility check on landing
  const axeResults = await new AxeBuilder({ page }).analyze();
  const seriousOrCritical = axeResults.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(seriousOrCritical).toEqual([]);

  // Mobile 390px + 320px checks
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.setViewportSize({ width: 390, height: 844 });
  const startCta = page.getByRole("link", { name: "Começar grátis" }).first();
  await expect(startCta).toBeInViewport();
  await expect(page.getByRole("link", { name: "Entrar", exact: true })).toBeVisible();
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 390);
  await page.screenshot({ path: testInfo.outputPath("landing-mobile.png"), fullPage: true, animations: "disabled" });

  await page.setViewportSize({ width: 320, height: 700 });
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 320);

  await page.setViewportSize({ width: 390, height: 844 });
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

  await startCta.click();
  await expect(page).toHaveURL(/\/cadastro$/);
  await expect(page.getByRole("heading", { name: "Criar conta grátis" })).toBeVisible();
});

test("serves the application pages from the single-server editor mount", async ({ page }) => {
  // No static export helper here: logo-vectorize-api --editor answers every page itself
  await page.route("**/v2/auth/session", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ authenticated: false, user: null, csrf_token: "" }),
    }),
  );
  await page.goto("/mesa");
  await expect(page).toHaveURL(/\/entrar\?voltar=%2Fapp%2Feditor$/);
  await expect(page.getByRole("heading", { name: "Entrar na sua conta" })).toBeVisible();
  await page.getByRole("link", { name: "Começar grátis" }).click();
  await expect(page.getByRole("heading", { name: "Criar conta grátis" })).toBeVisible();
});
