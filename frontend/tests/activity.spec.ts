import { test, expect } from "@playwright/test";
const tenant = "11111111-1111-4111-8111-111111111111";
const summary = {
    prepared: 15,
    answered: 10,
    abstained: 3,
    denied: 2,
    completed: 14,
    reported_tokens: 1234,
    unknown_usage: 1,
    p50_ms: 150,
    p95_ms: 950,
    requests_per_minute: 30,
    max_concurrent: 2,
    in_flight: 1,
};
test.beforeEach(async ({ page }) => {
    await page.route("**/v1/me", (route) =>
        route.fulfill({
            json: {
                user_id: "admin",
                display_name: "Elena",
                memberships: [
                    {
                        tenant_id: tenant,
                        tenant_name: "Operaciones",
                        role: "admin",
                    },
                ],
            },
        }),
    );
    await page.route("**/documents?*", (route) => route.fulfill({ json: [] }));
    await page.route("**/observability", (route) =>
        route.fulfill({ json: summary }),
    );
});
test("admin reads metrics, paginates events and clears them after permission loss", async ({
    page,
}) => {
    const events = Array.from({ length: 50 }, (_, i) => ({
        id: `event-${i}`,
        occurred_at: "2026-11-07T10:00:00Z",
        request_id: `request-${i}`,
        action: "answers.complete",
        outcome: "allowed",
        details: {
            llm_model: "<img src=x onerror=alert(1)>",
            usage: { total_tokens: 30 },
        },
    }));
    let denied = false;
    await page.route("**/audit?*", (route) =>
        denied
            ? route.fulfill({ status: 403, json: {} })
            : route.fulfill({
                  json: route.request().url().includes("before=") ? [] : events,
              }),
    );
    await page.goto("/app/");
    await page.getByLabel("Credencial de acceso").fill("private");
    await page.getByRole("button", { name: "Entrar al espacio" }).click();
    await page.getByRole("button", { name: "Actividad", exact: true }).click();
    await expect(
        page.getByRole("heading", { name: "Actividad y consumo" }),
    ).toBeVisible();
    await expect(
        page.getByText("1 generaciones sin consumo comunicado.", {
            exact: false,
        }),
    ).toBeVisible();
    await page.getByText("Ver datos de seguimiento").first().click();
    await expect(
        page.getByText("Modelo: <img src=x onerror=alert(1)>").first(),
    ).toBeVisible();
    await expect(page.locator(".event-list img")).toHaveCount(0);
    await page
        .getByRole("button", { name: "Cargar eventos anteriores" })
        .click();
    await expect(
        page.getByRole("button", { name: "Cargar eventos anteriores" }),
    ).toHaveCount(0);
    denied = true;
    await page.getByRole("button", { name: "Actualizar actividad" }).click();
    await expect(page.getByRole("alert")).toContainText("No tienes permiso");
    await expect(page.locator(".metric-grid")).toHaveCount(0);
    await expect(page.locator(".event-list")).toHaveCount(0);
});
test("reader has no activity controls and admin dashboard fits mobile", async ({
    page,
}) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.route("**/audit?*", (route) => route.fulfill({ json: [] }));
    await page.goto("/app/");
    await page.getByLabel("Credencial de acceso").fill("private");
    await page.getByRole("button", { name: "Entrar al espacio" }).click();
    await page.getByRole("button", { name: "Actividad", exact: true }).click();
    await expect(page.getByText("Todavía no hay eventos.")).toBeVisible();
    expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(390);
    await page.getByRole("button", { name: "Salir", exact: true }).click();
    await page.route("**/v1/me", (route) =>
        route.fulfill({
            json: {
                user_id: "viewer",
                display_name: "Lector",
                memberships: [
                    {
                        tenant_id: tenant,
                        tenant_name: "Operaciones",
                        role: "viewer",
                    },
                ],
            },
        }),
    );
    await page.getByLabel("Credencial de acceso").fill("reader");
    await page.getByRole("button", { name: "Entrar al espacio" }).click();
    await expect(
        page.getByRole("button", { name: "Biblioteca", exact: true }),
    ).toBeVisible();
    await expect(
        page.getByRole("button", { name: "Actividad", exact: true }),
    ).toHaveCount(0);
});
