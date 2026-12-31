import { expect, test } from "@playwright/test";

const origin = process.env.VECTORIZATION_TEST_ORIGIN?.trim();
const email = process.env.VECTORIZATION_TEST_EMAIL?.trim();
const password = process.env.VECTORIZATION_TEST_PASSWORD;

test.skip(
  !origin || !email || !password,
  "Requires a hosted test instance over HTTPS (VECTORIZATION_TEST_ORIGIN, VECTORIZATION_TEST_EMAIL, VECTORIZATION_TEST_PASSWORD).",
);
test.use({ ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 } });

test("authenticates via /entrar over HTTPS, loads /app, and returns to /entrar on sign out", async ({
  page,
}, testInfo) => {
  await page.goto(new URL("/app", origin!).href);
  await expect(page).toHaveURL(/\/entrar/);

  const loginHeading = page.getByRole("heading", { name: "Entrar na sua conta" });
  await expect(loginHeading).toBeVisible();
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 390);
  await page.screenshot({ path: testInfo.outputPath("hosted-login-mobile.png"), animations: "disabled" });

  await page.getByLabel(/^Email/).fill(email!);
  await page.getByLabel(/^Senha/).fill(password!);
  await page.getByRole("button", { name: "Entrar", exact: true }).click();

  await expect(page).toHaveURL(/\/app\/?$/);
  const appHeading = page.getByRole("heading", { name: "Início" });
  await expect(appHeading).toBeVisible();

  await page.reload();
  await expect(appHeading).toBeVisible();

  await page.getByRole("button", { name: /Menu da conta/ }).click();
  await page.getByRole("menuitem", { name: "Sair" }).click();

  await expect(page).toHaveURL(/\/entrar/);
  await expect(loginHeading).toBeVisible();
});
