import { expect, test } from "@playwright/test";

const origin = process.env.VECTORIZATION_TEST_ORIGIN;
const accessKey = process.env.VECTORIZATION_TEST_ACCESS_KEY;

test.skip(!origin || !accessKey, "Requires a hosted test instance over HTTPS.");
test.use({ ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 } });

test("opens login from the landing page, authenticates over HTTPS, and returns on sign out", async ({ page }, testInfo) => {
  await page.goto(origin!);
  const landing = page.getByRole("heading", { name: "Separe seus logos. Exporte em vetor." });
  const access = page.getByRole("button", { name: "Acessar a mesa", exact: true }).first();
  const dialog = page.getByRole("dialog", { name: "Acessar a mesa" });
  const key = dialog.getByLabel("Chave de acesso");
  const signIn = dialog.getByRole("button", { name: "Entrar", exact: true });
  const editor = page.getByRole("heading", { name: "Mesa de vetorização" });

  await expect(landing).toBeVisible();
  await expect(editor).toHaveCount(0);
  await expect(dialog).toHaveCount(0);
  await access.click();
  await expect(key).toBeFocused();
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 390);
  await page.screenshot({ path: testInfo.outputPath("login-mobile.png"), animations: "disabled" });
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(access).toBeFocused();

  await page.goto(new URL("/mesa", origin!).href);
  await expect(page).toHaveURL(new URL("/", origin!).href);
  await expect(key).toBeFocused();
  await expect(editor).toHaveCount(0);
  await key.fill("chave incorreta");
  await signIn.click();
  await expect(dialog.getByRole("alert")).toContainText("Chave de acesso inválida.");
  await expect(editor).toHaveCount(0);

  await key.fill(accessKey!);
  await signIn.click();
  await expect(page).toHaveURL(/\/mesa$/);
  await expect(editor).toBeVisible();
  await page.reload();
  await expect(editor).toBeVisible();

  await page.getByRole("button", { name: "Sair da conta" }).click();
  await expect(landing).toBeVisible();
  await expect(dialog).toHaveCount(0);
  await expect(editor).toHaveCount(0);
  await access.click();
  await expect(key).toBeFocused();
});
