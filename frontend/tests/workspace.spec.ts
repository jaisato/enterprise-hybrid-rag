import { test, expect } from "@playwright/test";
const tenant = "11111111-1111-4111-8111-111111111111";
test.beforeEach(async ({ page }) => {
    await page.route("**/v1/me", (route) =>
        route.fulfill({
            json: {
                user_id: "user",
                display_name: "Elena",
                memberships: [
                    {
                        tenant_id: tenant,
                        tenant_name: "Equipo editorial",
                        role: "viewer",
                    },
                ],
            },
        }),
    );
    await page.route("**/v1/tenants/*/documents?*", (route) =>
        route.fulfill({
            json: [
                {
                    id: "doc",
                    title: "Manual de bienvenida",
                    required_role: "viewer",
                    active_version: 1,
                    created_at: "2026-11-07",
                },
            ],
        }),
    );
});
test("session is memory-only, scopes library and clears on logout", async ({
    page,
}) => {
    await page.goto("/app/");
    await page.getByLabel("Credencial de acceso").fill("synthetic-token");
    await page.getByRole("button", { name: "Entrar al espacio" }).click();
    await expect(
        page.getByRole("heading", { name: "Biblioteca", exact: true }),
    ).toBeVisible();
    await expect(page.getByText("Manual de bienvenida")).toBeVisible();
    expect(
        await page.evaluate(() => [localStorage.length, sessionStorage.length]),
    ).toEqual([0, 0]);
    await page.getByRole("button", { name: "Salir", exact: true }).click();
    await expect(page.getByText("Manual de bienvenida")).toHaveCount(0);
    await expect(page.getByLabel("Credencial de acceso")).toHaveValue("");
});
test("unauthorized session clears data and reports expiry", async ({
    page,
}) => {
    await page.route("**/v1/me", (route) =>
        route.fulfill({ status: 401, json: { detail: "private" } }),
    );
    await page.goto("/app/");
    await page.getByLabel("Credencial de acceso").fill("expired");
    await page.getByRole("button", { name: "Entrar al espacio" }).click();
    await expect(page.getByRole("alert")).toContainText("caducado");
    await expect(page.getByRole("alert")).not.toContainText("private");
});
test("untrusted document names render as text and mobile fits", async ({
    page,
}) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.route("**/v1/tenants/*/documents?*", (route) =>
        route.fulfill({
            json: [
                {
                    id: "doc",
                    title: "<img src=x onerror=alert(1)>",
                    required_role: "viewer",
                    active_version: null,
                    created_at: "2026-11-07",
                },
            ],
        }),
    );
    await page.goto("/app/");
    await page.getByLabel("Credencial de acceso").fill("synthetic-token");
    await page.getByRole("button", { name: "Entrar al espacio" }).click();
    await expect(page.getByText("<img src=x onerror=alert(1)>")).toBeVisible();
    await expect(page.locator("img")).toHaveCount(0);
    expect(
        await page.evaluate(
            () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
    ).toBe(true);
});
