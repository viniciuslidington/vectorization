import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { mountStaticExport } from "./static-export-helper";

type MockAuthState = {
  authenticated: boolean;
  emailVerified: boolean;
  csrfToken: string;
  refreshCalls: number;
  resendCalls: number;
  lastCsrfHeader: string | null;
  forceTokenExpiredOnce: boolean;
  /** The browser dropped the access cookie; the refresh cookie is still valid. */
  accessCookieExpired: boolean;
};

async function assertNoSeriousA11yViolations(page: Page, routeLabel: string) {
  const results = await new AxeBuilder({ page }).analyze();
  const serious = results.violations.filter(
    (violation) => violation.impact === "serious" || violation.impact === "critical",
  );
  expect(serious, `Axe violations on ${routeLabel}`).toEqual([]);
}

async function setupMockAuth(page: Page, initial?: Partial<MockAuthState>): Promise<MockAuthState> {
  const state: MockAuthState = {
    authenticated: false,
    emailVerified: false,
    csrfToken: "csrf-test-token-123",
    refreshCalls: 0,
    resendCalls: 0,
    lastCsrfHeader: null,
    forceTokenExpiredOnce: false,
    accessCookieExpired: false,
    ...initial,
  };

  await mountStaticExport(page);

  await page.route(/\/v2\/me(\/usage)?$/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/v2/me/usage") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          plan: "free",
          period: "202612",
          resets_at: "2027-01-01T00:00:00Z",
          regions_used: 0,
          regions_limit: 50,
          storage_bytes_used: 0,
          storage_bytes_limit: 209715200,
          max_file_bytes: 26214400,
          max_pages: 20,
          max_print_dpi: 300,
          print_exports_require_verified_email: true,
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "usr-1",
        email: "ana@grafica.example",
        display_name: "Ana Paula",
        email_verified: state.emailVerified,
        has_password: true,
        providers: [],
        status: "active",
        terms_version: "2026-01",
        accepted_at: "2026-01-01T00:00:00Z",
        created_at: "2026-01-01T00:00:00Z",
        last_login_at: "2026-01-01T00:00:00Z",
      }),
    });
  });

  await page.route(/\/v2\/projects(\/.*)?$/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/v2/projects") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], next_cursor: null }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "proj-1",
        name: "Projeto (proj-1)",
        document_count: 0,
        asset_count: 0,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
        documents: [],
        assets: [],
        jobs: [],
      }),
    });
  });

  await page.route(/\/v2\/assets/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], next_cursor: null }),
    });
  });

  await page.route(/\/v2\/documents\//, async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname.endsWith("/selection")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ revision: 0, actor: null, regions: [] }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "doc-1",
        project_id: "proj-1",
        filename_display: "Editor de vetorização (doc-1)",
        source_format: "png",
        size_bytes: 1024,
        sha256: "abc",
        status: "ready",
        page_count: 1,
        pages: [],
        candidate_count: 0,
        selection: { revision: 0, actor: null, regions: [] },
        created_at: "2026-01-01T00:00:00Z",
      }),
    });
  });

  await page.route("**/v2/auth/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;

    if (path === "/v2/auth/session" && request.method() === "GET") {
      const signedIn = state.authenticated && !state.accessCookieExpired;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          authenticated: signedIn,
          csrf_token: signedIn ? state.csrfToken : "",
          user: signedIn
            ? {
                id: "usr-1",
                email: "ana@grafica.example",
                display_name: "Ana Paula",
                email_verified: state.emailVerified,
                has_password: true,
                providers: [],
              }
            : null,
        }),
      });
      return;
    }

    if (path === "/v2/auth/login" && request.method() === "POST") {
      const body = request.postDataJSON() as { email?: string; password?: string };
      if (body.email === "ana@grafica.example" && body.password === "senha-segura-10") {
        state.authenticated = true;
        await route.fulfill({ status: 204 });
      } else {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "INVALID_CREDENTIALS", message: "Invalid credentials." },
          }),
        });
      }
      return;
    }

    if (path === "/v2/auth/register" && request.method() === "POST") {
      const body = request.postDataJSON() as { email?: string; display_name?: string };
      if (body.email === "existente@grafica.example") {
        await route.fulfill({
          status: 409,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "EMAIL_TAKEN", message: "Email already exists." },
          }),
        });
        return;
      }
      state.authenticated = true;
      state.emailVerified = false;
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          authenticated: true,
          csrf_token: state.csrfToken,
          user: {
            id: "usr-new",
            email: body.email ?? "nova@grafica.example",
            display_name: body.display_name ?? "",
            email_verified: false,
            has_password: true,
            providers: [],
          },
        }),
      });
      return;
    }

    if (path === "/v2/auth/password/forgot" && request.method() === "POST") {
      await route.fulfill({ status: 202 });
      return;
    }

    if (path === "/v2/auth/password/reset" && request.method() === "POST") {
      const body = request.postDataJSON() as { token?: string };
      if (body.token === "valid-reset-token") {
        state.authenticated = true;
        await route.fulfill({ status: 204 });
      } else {
        await route.fulfill({
          status: 422,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "INVALID_TOKEN", message: "Invalid token.", issue: null },
          }),
        });
      }
      return;
    }

    if (path === "/v2/auth/verify-email" && request.method() === "POST") {
      const body = request.postDataJSON() as { token?: string };
      if (body.token === "valid-verify-token") {
        state.emailVerified = true;
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ message: "Email verificado com sucesso." }),
        });
      } else {
        await route.fulfill({
          status: 422,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "INVALID_TOKEN", message: "Invalid token.", issue: null },
          }),
        });
      }
      return;
    }

    if (path === "/v2/auth/verify-email/resend" && request.method() === "POST") {
      state.lastCsrfHeader = request.headers()["x-csrf-token"] ?? null;
      if (state.accessCookieExpired) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "AUTH_REQUIRED", message: "Autenticação necessária." },
          }),
        });
        return;
      }
      if (state.forceTokenExpiredOnce) {
        state.forceTokenExpiredOnce = false;
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "TOKEN_EXPIRED", message: "Token expired." },
          }),
        });
        return;
      }
      state.resendCalls += 1;
      await route.fulfill({ status: 202 });
      return;
    }

    if (path === "/v2/auth/refresh" && request.method() === "POST") {
      state.refreshCalls += 1;
      if (!state.authenticated) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "AUTH_REQUIRED", message: "Sessão não encontrada." },
          }),
        });
        return;
      }
      state.accessCookieExpired = false;
      await route.fulfill({ status: 204 });
      return;
    }

    if ((path === "/v2/auth/logout" || path === "/v2/auth/logout-all") && request.method() === "POST") {
      state.authenticated = false;
      await route.fulfill({ status: 204 });
      return;
    }

    await route.fallback();
  });

  return state;
}

test("handles login, safe return redirect, Google error notice, and axe on /entrar", async ({ page }) => {
  await setupMockAuth(page);

  await page.goto("/entrar?erro=google&voltar=https://evil.example/phish");
  await expect(page.getByRole("heading", { name: "Entrar na sua conta" })).toBeVisible();
  await expect(page.getByText("Não foi possível entrar com o Google.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Continuar com Google" })).toHaveAttribute(
    "href",
    /\/v2\/auth\/oauth\/google\/start\?return_to=%2Fapp/,
  );

  const email = page.getByLabel("Email");
  const password = page.getByLabel("Senha");
  await expect(email).toHaveAttribute("autocomplete", "email");
  await expect(password).toHaveAttribute("autocomplete", "current-password");

  await assertNoSeriousA11yViolations(page, "/entrar");

  // Invalid credentials show non-enumerating error
  await email.fill("desconhecido@grafica.example");
  await password.fill("qualquer-senha-10");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Email ou senha incorretos." })).toBeVisible();

  // Valid login redirects safely to /app (since external voltar was sanitized)
  await email.fill("ana@grafica.example");
  await password.fill("senha-segura-10");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page).toHaveURL(/\/app$/);
  await expect(page.getByRole("heading", { name: "Início" })).toBeVisible();
});

test("handles signup, password strength, 409 conflict links, and unverified banner on /app", async ({ page }) => {
  const state = await setupMockAuth(page);

  await page.goto("/cadastro");
  await expect(page.getByRole("heading", { name: "Criar conta grátis" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Continuar com Google" })).toBeVisible();

  const email = page.getByLabel(/^Email/);
  const password = page.getByLabel(/^Senha/);
  const name = page.getByLabel("Nome (opcional)");
  await expect(email).toHaveAttribute("autocomplete", "email");
  await expect(password).toHaveAttribute("autocomplete", "new-password");
  await expect(name).toHaveAttribute("autocomplete", "name");

  await assertNoSeriousA11yViolations(page, "/cadastro");

  // Password strength indicator reflects < 10 vs >= 10 chars
  await password.fill("curta");
  await expect(page.getByText(/Muito curta/)).toBeVisible();
  await password.fill("MinhaSenhaForte2026!");
  await expect(page.getByText(/Forte/)).toBeVisible();

  // Conflict 409 EMAIL_TAKEN shows login and recovery links
  await email.fill("existente@grafica.example");
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Criar conta grátis" }).click();
  await expect(page.getByText("Este email já está cadastrado.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Entrar na conta" })).toHaveAttribute("href", "/entrar");
  await expect(page.getByRole("link", { name: "Recuperar senha" })).toHaveAttribute("href", "/recuperar-senha");

  // Successful registration lands directly in /app with unverified-email banner
  await email.fill("nova@grafica.example");
  await name.fill("Nova Conta");
  await page.getByRole("button", { name: "Criar conta grátis" }).click();
  await expect(page).toHaveURL(/\/app$/);
  await expect(page.getByText(/Confirme seu email para liberar exportações para impressão/)).toBeVisible();

  // Force a single 401 TOKEN_EXPIRED on resend to verify single-flight refresh + X-CSRF-Token retry
  state.refreshCalls = 0;
  state.forceTokenExpiredOnce = true;
  await page.getByRole("button", { name: "Reenviar email" }).click();
  await expect(page.getByText(/Enviamos um novo link de confirmação/).first()).toBeVisible();
  expect(state.refreshCalls).toBe(1);
  expect(state.resendCalls).toBe(1);
  expect(state.lastCsrfHeader).toBe(state.csrfToken);
});

test("renews the session from the refresh cookie after the access cookie expires", async ({ page }) => {
  const state = await setupMockAuth(page, { authenticated: true, accessCookieExpired: true });

  // Page load: the session route reports signed out until the refresh succeeds
  await page.goto("/app");
  await expect(page.getByRole("heading", { name: "Início" })).toBeVisible();
  await expect(page).toHaveURL(/\/app$/);
  expect(state.refreshCalls).toBe(1);

  // Open page: a request answered with AUTH_REQUIRED is refreshed and repeated
  state.refreshCalls = 0;
  state.accessCookieExpired = true;
  await page.getByRole("button", { name: "Reenviar email" }).click();
  await expect(page.getByText(/Enviamos um novo link de confirmação/).first()).toBeVisible();
  expect(state.refreshCalls).toBe(1);
  expect(state.resendCalls).toBe(1);
  expect(state.lastCsrfHeader).toBe(state.csrfToken);

  // Refresh cookie gone too: the person goes to the login page
  state.authenticated = false;
  state.accessCookieExpired = true;
  await page.reload();
  await expect(page).toHaveURL(/\/entrar\?voltar=%2Fapp$/);
});

test("handles forgot password, reset password, and verify email flows + axe", async ({ page }) => {
  await setupMockAuth(page);

  await page.goto("/recuperar-senha");
  await expect(page.getByRole("heading", { name: "Recuperar senha" })).toBeVisible();
  await assertNoSeriousA11yViolations(page, "/recuperar-senha");
  await page.getByLabel("Email").fill("ana@grafica.example");
  await page.getByRole("button", { name: "Enviar link de recuperação" }).click();
  await expect(page.getByText(/Se houver uma conta com este email, enviamos um link/)).toBeVisible();

  await page.goto("/redefinir-senha?token=valid-reset-token");
  await expect(page.getByRole("heading", { name: "Definir nova senha" })).toBeVisible();
  await assertNoSeriousA11yViolations(page, "/redefinir-senha");
  await page.getByLabel(/^Nova senha/).fill("nova-senha-super-segura-10");
  await page.getByLabel(/^Confirmar nova senha/).fill("nova-senha-super-segura-10");
  await page.getByRole("button", { name: "Salvar nova senha" }).click();
  await expect(page).toHaveURL(/\/app$/);

  await page.goto("/verificar-email?token=valid-verify-token");
  await expect(page.getByText(/Email confirmado!/)).toBeVisible();
  await assertNoSeriousA11yViolations(page, "/verificar-email");

  await page.goto("/verificar-email?token=expired-token");
  await expect(page.getByText(/Não foi possível confirmar o email/)).toBeVisible();
});

test("redirects unauthenticated /app visits and navigates authenticated /app/* shell cleanly on desktop and 320px/390px", async ({ page }) => {
  await setupMockAuth(page, { authenticated: false });
  await page.goto("/app/projetos");
  await expect(page).toHaveURL(/\/entrar\?voltar=%2Fapp%2Fprojetos/);

  // Now test authenticated navigation across all /app/* routes + axe
  await setupMockAuth(page, { authenticated: true, emailVerified: true });

  const appRoutes = [
    { url: "/app", heading: "Início" },
    { url: "/app/projetos", heading: "Projetos" },
    { url: "/app/projeto?id=proj-1", heading: "Projeto (proj-1)" },
    { url: "/app/editor?doc=doc-1", heading: "Editor de vetorização (doc-1)" },
    { url: "/app/logos", heading: "Todos os logos" },
    { url: "/app/conta", heading: "Conta" },
    { url: "/app/dev/ui", heading: "Catálogo de Design System (UX-01)" },
  ];

  for (const routeInfo of appRoutes) {
    await page.goto(routeInfo.url);
    await expect(page.getByRole("heading", { name: routeInfo.heading, exact: true })).toBeVisible();
    await assertNoSeriousA11yViolations(page, routeInfo.url);
  }

  // Ensure heading check matches Conta exact
  await page.goto("/app/conta");
  await expect(page.getByRole("heading", { name: "Conta", exact: true })).toBeVisible();
  await page.goto("/app");
  const collapseBtn = page.getByRole("button", { name: "Recolher barra lateral" });
  await collapseBtn.click();
  await expect(page.getByRole("button", { name: "Expandir barra lateral" })).toBeVisible();

  // Responsive 390px mobile drawer & 320px zero horizontal overflow
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 390);
  await page.getByRole("button", { name: "Abrir menu de navegação" }).click();
  await page.getByRole("link", { name: "Projetos" }).click();
  await expect(page).toHaveURL(/\/app\/projetos$/);

  await page.setViewportSize({ width: 320, height: 700 });
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 320);

  // Sign out via user menu
  await page.getByRole("button", { name: /Menu da conta/ }).click();
  await page.getByRole("menuitem", { name: "Sair" }).click();
  await expect(page).toHaveURL(/\/entrar$/);
});

test("renders legal and pricing pages cleanly with zero serious/critical axe violations", async ({ page }) => {
  await mountStaticExport(page);

  await page.route(/\/v2\/me(\/usage)?$/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/v2/me/usage") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          plan: "free",
          period: "202612",
          resets_at: "2027-01-01T00:00:00Z",
          regions_used: 0,
          regions_limit: 50,
          storage_bytes_used: 0,
          storage_bytes_limit: 209715200,
          max_file_bytes: 26214400,
          max_pages: 20,
          max_print_dpi: 300,
          print_exports_require_verified_email: true,
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "usr-1",
        email: "ana@grafica.example",
        display_name: "Ana Paula",
        email_verified: true,
        has_password: true,
        providers: [],
        status: "active",
        terms_version: "2026-01",
        accepted_at: "2026-01-01T00:00:00Z",
        created_at: "2026-01-01T00:00:00Z",
        last_login_at: "2026-01-01T00:00:00Z",
      }),
    });
  });

  await page.route(/\/v2\/projects(\/.*)?$/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/v2/projects") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], next_cursor: null }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "proj-1",
        name: "Projeto (proj-1)",
        document_count: 0,
        asset_count: 0,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
        documents: [],
        assets: [],
        jobs: [],
      }),
    });
  });

  await page.route(/\/v2\/assets/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], next_cursor: null }),
    });
  });

  await page.route(/\/v2\/documents\//, async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname.endsWith("/selection")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ revision: 0, actor: null, regions: [] }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "doc-1",
        project_id: "proj-1",
        filename_display: "Editor de vetorização (doc-1)",
        source_format: "png",
        size_bytes: 1024,
        sha256: "abc",
        status: "ready",
        page_count: 1,
        pages: [],
        candidate_count: 0,
        selection: { revision: 0, actor: null, regions: [] },
        created_at: "2026-01-01T00:00:00Z",
      }),
    });
  });

  const publicRoutes = [
    { url: "/termos", heading: "Termos de uso" },
    { url: "/privacidade", heading: "Política de privacidade" },
    { url: "/licencas", heading: "Licenças e atribuições de código aberto" },
    { url: "/precos", heading: "Planos e limites" },
  ];

  for (const routeInfo of publicRoutes) {
    await page.goto(routeInfo.url);
    await expect(page.getByRole("heading", { name: routeInfo.heading })).toBeVisible();
    await assertNoSeriousA11yViolations(page, routeInfo.url);
  }

  // Verify 320px overflow on legal page
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto("/licencas");
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 320);
});
