import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { signUpViaUi, startV2TestStack, type V2TestStack } from "./v2-server-helper";

const testDatabaseUrl = process.env.VECTORIZATION_TEST_DATABASE_URL?.trim();

test.skip(
  !testDatabaseUrl,
  "Requires VECTORIZATION_TEST_DATABASE_URL for real /v2 library & account E2E tests.",
);

let stack: V2TestStack;

async function assertNoSeriousA11yViolations(page: Page, routeLabel: string) {
  const results = await new AxeBuilder({ page }).analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious, `Axe violations on ${routeLabel}`).toEqual([]);
}

test.beforeAll(async () => {
  test.setTimeout(60_000);
  stack = await startV2TestStack(testDatabaseUrl!, { withWorker: true });
});

test.afterAll(async () => {
  await stack?.stop();
});

test("covers /app first-use sample upload, /app/projetos CRUD with 10s undo, /app/projeto, /app/logos, /app/conta, and axe", async ({ page }) => {
  test.setTimeout(60_000);
  const email = `lib-${randomUUID()}@grafica.example`;
  await signUpViaUi(page, stack.origin, email, "senha-segura-10", "Ana Gráfica");

  // 1. /app first-use empty state + sample file upload + axe
  await expect(page.getByText("Comece com seu primeiro arquivo")).toBeVisible();
  await assertNoSeriousA11yViolations(page, "/app");

  await page.getByRole("button", { name: "Testar com um arquivo de exemplo" }).click();
  await expect(page).toHaveURL(/\/app\/editor\?doc=/, { timeout: 20_000 });
  await expect(page.getByRole("img", { name: "Prévia da página 1" })).toBeVisible();

  // 2. /app/projetos: list, search, rename, delete + undo toast + axe
  await page.goto(`${stack.origin}/app/projetos`);
  await expect(page.getByText("exemplo-logos")).toBeVisible();
  await assertNoSeriousA11yViolations(page, "/app/projetos");

  await page.getByRole("textbox", { name: "Buscar projetos" }).fill("exemplo");
  await page.getByRole("button", { name: "Buscar", exact: true }).click();
  await expect(page).toHaveURL(/\?q=exemplo/);
  await expect(page.getByText("exemplo-logos")).toBeVisible();

  // Delete + 10s Undo toast
  await page.getByRole("button", { name: /Ações de exemplo-logos/ }).click();
  await page.getByRole("menuitem", { name: "Excluir" }).click();
  await expect(page.getByRole("button", { name: "Desfazer" })).toBeVisible();
  await page.getByRole("button", { name: "Desfazer" }).click();
  await expect(page.getByText("exemplo-logos")).toBeVisible();

  // 3. /app/projeto?id= + axe
  await page.getByRole("link", { name: /exemplo-logos/ }).first().click();
  await expect(page).toHaveURL(/\/app\/projeto\?id=/);
  await expect(page.getByText("exemplo-logos.png")).toBeVisible();
  await assertNoSeriousA11yViolations(page, "/app/projeto");

  // 4. /app/logos + axe
  await page.goto(`${stack.origin}/app/logos`);
  await expect(page.getByRole("heading", { name: "Todos os logos" })).toBeVisible();
  await assertNoSeriousA11yViolations(page, "/app/logos");

  // 5. /app/conta: update profile, sessions, export data, delete modal + axe
  await page.goto(`${stack.origin}/app/conta`);
  await expect(page.getByLabel("Email", { exact: true })).toHaveValue(email);
  await assertNoSeriousA11yViolations(page, "/app/conta");

  await page.getByLabel("Nome de exibição").fill("Ana Atualizada");
  await page.getByRole("button", { name: "Salvar alterações" }).click();
  await expect(page.getByText("Perfil atualizado.")).toBeVisible();
  await expect(page.getByText("Dispositivo atual")).toBeVisible();

  // 6. Legacy /mesa redirects to /app/editor
  await page.goto(`${stack.origin}/mesa`);
  await expect(page).toHaveURL(/\/app\/editor/);
});

test("loads every page of the saved-logo library", async ({ page }) => {
  await signUpViaUi(page, stack.origin, `pages-${randomUUID()}@grafica.example`, "senha-segura-10", "Ana Gráfica");

  const total = 30;
  const asset = (index: number) => ({
    id: `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`,
    project_id: "00000000-0000-4000-8000-999999999999",
    name: `Logo ${index}`,
    strategy: "native_vector",
    svg_bytes: 100,
    sha256: "0".repeat(64),
    created_at: "2026-12-01T00:00:00Z",
    preview_url: `/v2/assets/${index}/preview`,
    svg_url: `/v2/assets/${index}/svg`,
  });
  let failNextPage = true;
  await page.route(/\/v2\/assets(\?|$)/, async (route) => {
    const cursor = new URL(route.request().url()).searchParams.get("cursor");
    if (cursor && failNextPage) {
      failNextPage = false;
      await route.fulfill({ status: 422, json: { error: { code: "INVALID_REQUEST", message: "x" } } });
      return;
    }
    const start = Number(cursor ?? 0);
    const end = Math.min(start + 24, total);
    await route.fulfill({
      json: {
        items: Array.from({ length: end - start }, (_, offset) => asset(start + offset)),
        next_cursor: end < total ? String(end) : null,
      },
    });
  });

  await page.goto(`${stack.origin}/app/logos`);
  const tiles = page.getByRole("article");
  const loadMore = page.getByRole("button", { name: "Carregar mais logos" });
  await expect(tiles).toHaveCount(24);

  // A failed page keeps the loaded logos and can be retried.
  await loadMore.click();
  await expect(page.getByText("Não foi possível carregar mais logos.")).toBeVisible();
  await expect(tiles).toHaveCount(24);

  await loadMore.click();
  await expect(tiles).toHaveCount(total);
  await expect(loadMore).toBeHidden();
  await assertNoSeriousA11yViolations(page, "/app/logos with 30 logos");
});

test("keeps an announced project deletion, and its undo, after leaving the page", async ({ page }) => {
  test.setTimeout(60_000);
  await signUpViaUi(page, stack.origin, `delete-${randomUUID()}@grafica.example`, "senha-segura-10", "Ana Gráfica");
  const nav = page.getByRole("navigation").first();
  const openProjects = () => nav.getByRole("link", { name: "Projetos", exact: true }).click();
  const goHome = async () => {
    await nav.getByRole("link", { name: "Início", exact: true }).click();
    await expect(page).toHaveURL(/\/app$/);
  };
  const remove = async (name: string) => {
    await page.getByRole("button", { name: `Ações de ${name}` }).click();
    await page.getByRole("menuitem", { name: "Excluir" }).click();
  };
  const project = (name: string) => page.getByRole("link", { name, exact: true });

  await openProjects();
  for (const name of ["Alfa", "Beta"]) {
    await page.getByRole("button", { name: "Novo projeto" }).click();
    await page.getByLabel("Nome do projeto").fill(name);
    await page.getByRole("button", { name: "Criar", exact: true }).click();
    await expect(project(name)).toBeVisible();
  }

  // Undo still works from another page
  await remove("Alfa");
  await goHome();
  await expect(project("Beta")).toBeVisible();
  await expect(project("Alfa")).toBeHidden();
  await page.getByRole("button", { name: "Desfazer" }).click();
  await expect(project("Alfa")).toBeVisible();

  // Without undo, the deletion is sent from another page
  await openProjects();
  const sent = page.waitForResponse((res) => res.request().method() === "DELETE", { timeout: 15_000 });
  await remove("Alfa");
  await goHome();
  expect((await sent).ok()).toBe(true);
  await openProjects();
  await expect(project("Beta")).toBeVisible();
  await expect(project("Alfa")).toBeHidden();

  // Closing or reloading the tab sends it at once
  await remove("Beta");
  await expect(async () => {
    await page.reload();
    await expect(page.getByText("Nenhum projeto")).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 15_000 });
});

test("loads every page of the project list and of a search", async ({ page }) => {
  await signUpViaUi(page, stack.origin, `projects-${randomUUID()}@grafica.example`, "senha-segura-10", "Ana Gráfica");
  const created = await page.evaluate(async () => {
    const session = (await (await fetch("/v2/auth/session")).json()) as { csrf_token: string };
    const statuses: number[] = [];
    for (let index = 0; index < 50; index += 1) {
      const response = await fetch("/v2/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": session.csrf_token },
        body: JSON.stringify({ name: `Cliente ${index}` }),
      });
      statuses.push(response.status);
    }
    return statuses;
  });
  expect(new Set(created)).toEqual(new Set([201]));

  const cards = page.getByRole("article");
  const loadMore = page.getByRole("button", { name: "Carregar mais projetos" });
  for (const path of ["/app/projetos", "/app/projetos?q=Cliente"]) {
    await page.goto(`${stack.origin}${path}`);
    await expect(cards).toHaveCount(48);
    await expect(page.getByText("Cliente 0", { exact: true })).toHaveCount(0);
    await loadMore.click();
    await expect(cards).toHaveCount(50);
    await expect(page.getByText("Cliente 0", { exact: true })).toBeVisible();
    await expect(loadMore).toBeHidden();
  }
});

test("sets a first password for a Google-only account through the emailed link", async ({ page }) => {
  const email = `google-${randomUUID()}@grafica.example`;
  await signUpViaUi(page, stack.origin, email, "senha-segura-10", "Ana Gráfica");
  stack.removePassword(email);

  await page.goto(`${stack.origin}/app/conta`);
  await expect(page.getByText("Conta sem senha (acesso via Google)")).toBeVisible();
  await expect(page.getByLabel(/^Senha atual/)).toHaveCount(0);
  await assertNoSeriousA11yViolations(page, "/app/conta without a password");
  await page.getByRole("button", { name: "Enviar link para definir senha" }).click();
  await expect(page.getByText(`Enviamos um link para ${email}.`)).toBeVisible();

  await expect.poll(() => stack.passwordResetToken(email), { timeout: 15_000 }).not.toBeNull();
  await page.goto(`${stack.origin}/redefinir-senha?token=${await stack.passwordResetToken(email)}`);
  await page.getByLabel(/^Nova senha/).fill("primeira-senha-10");
  await page.getByLabel(/^Confirmar nova senha/).fill("primeira-senha-10");
  await page.getByRole("button", { name: "Salvar nova senha" }).click();
  await expect(page).toHaveURL(/\/app$/);

  await page.goto(`${stack.origin}/app/conta`);
  await expect(page.getByText("Senha definida")).toBeVisible();
  await expect(page.getByRole("button", { name: "Alterar senha" })).toBeVisible();
});
