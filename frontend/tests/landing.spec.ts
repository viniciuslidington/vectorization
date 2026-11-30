import { expect, test } from "@playwright/test";

test("presents the product on desktop and mobile and opens the local workbench", async ({ page }, testInfo) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Separe seus logos. Exporte em vetor." })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Mesa de vetorização" })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("landing-desktop.png"), fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  const access = page.getByRole("button", { name: "Acessar a mesa", exact: true }).first();
  await expect(access).toBeInViewport();
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 390);
  await page.screenshot({ path: testInfo.outputPath("landing-mobile.png"), fullPage: true });
  await access.click();
  await expect(page).toHaveURL(/\/mesa$/);
  await expect(page.getByLabel("Escolher arquivo", { exact: true })).toBeEnabled();
});
