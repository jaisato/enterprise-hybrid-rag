import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test, expect } from "@playwright/test";
import type { Page } from "@playwright/test";
interface Data {
    tenant_id: string;
    other_tenant_id: string;
    public_document_id: string;
    upload_path: string;
    accounts: Record<string, { access_token: string }>;
}
const data: Data = process.env.EHR_BROWSER_DATA
    ? JSON.parse(readFileSync(process.env.EHR_BROWSER_DATA, "utf8"))
    : {};
async function login(page: Page, name: string) {
    await page.goto("/app/");
    await page
        .getByLabel("Credencial de acceso")
        .fill(data.accounts[name].access_token);
    await page.getByRole("button", { name: "Entrar al espacio" }).click();
    await expect(
        page.getByRole("heading", { name: "Biblioteca", exact: true }),
    ).toBeVisible();
}
async function captureDemo(page: Page, name: string) {
    const directory = process.env.EHR_SCREENSHOT_DIR;
    if (!directory) return;
    mkdirSync(directory, { recursive: true });
    await page.setViewportSize({ width: 1280, height: 1000 });
    await page.screenshot({
        path: join(directory, `${name}.png`),
        fullPage: name === "admin-library",
        animations: "disabled",
    });
}
test("reader gets a cited answer and source context from the real API", async ({
    page,
}) => {
    await login(page, "viewer");
    await expect(
        page.getByRole("button", { name: "Manual público" }),
    ).toBeVisible();
    await expect(page.getByText("Manual restringido")).toHaveCount(0);
    await expect(
        page.getByRole("button", { name: "Subir documento" }),
    ).toHaveCount(0);
    await page.getByRole("button", { name: "Consultas", exact: true }).click();
    await page.getByLabel("Tu pregunta").fill("¿Cuántos días de vacaciones?");
    await page.getByRole("button", { name: "Consultar →" }).click();
    await expect(
        page.getByText("Las vacaciones son veinte días. [1]"),
    ).toBeVisible();
    await page.getByText("Manual público", { exact: true }).click();
    await expect(
        page.getByText("Las vacaciones son veinte días.", { exact: true }),
    ).toBeVisible();
    await page
        .getByRole("button", { name: "Ver documento y contexto" })
        .click();
    await expect(
        page.getByRole("dialog").getByText("Las vacaciones son veinte días."),
    ).toBeVisible();
    await page.getByRole("button", { name: "Cerrar ventana" }).click();
    await page.getByLabel("Tu pregunta").fill("Consulta sin evidencia");
    await page.getByRole("button", { name: "Consultar →" }).click();
    await expect(
        page.getByText("Sin evidencia suficiente", { exact: true }),
    ).toBeVisible();
});
test("editor uploads a real DOCX and publishes a second version", async ({
    page,
}) => {
    await login(page, "editor");
    await page.getByRole("button", { name: "Subir documento" }).click();
    await page.getByLabel("Título", { exact: true }).fill("Guía del navegador");
    await page.getByLabel("Archivo PDF o DOCX").setInputFiles(data.upload_path);
    await page.getByRole("button", { name: "Enviar documento" }).click();
    await expect(page.getByText("Procesado", { exact: true })).toBeVisible({
        timeout: 30000,
    });
    await page.getByRole("button", { name: "Ver texto v1" }).click();
    await expect(
        page.getByRole("region", { name: "Texto extraído" }),
    ).toBeVisible();
    await page.getByRole("button", { name: "Añadir versión" }).click();
    await page.getByLabel("Archivo PDF o DOCX").setInputFiles(data.upload_path);
    await page.getByRole("button", { name: "Enviar documento" }).click();
    await expect(
        page.getByRole("button", { name: "Ver texto v2" }),
    ).toBeVisible({ timeout: 30000 });
    await expect(page.getByText("Versión activa: v2")).toBeVisible();
    await captureDemo(page, "document-versions");
});
test("admin and outsider retain distinct scopes and cannot forge the tenant", async ({
    page,
    request,
}) => {
    await login(page, "admin");
    await expect(
        page.getByRole("button", { name: "Manual restringido" }),
    ).toBeVisible();
    await captureDemo(page, "admin-library");
    await page.getByRole("button", { name: "Actividad", exact: true }).click();
    await expect(
        page.getByRole("heading", { name: "Actividad y consumo" }),
    ).toBeVisible();
    await expect(
        page.getByRole("region", { name: "Registro de actividad" }),
    ).toBeVisible();
    await expect(
        page.getByText("Hasta 30 consultas/minuto", { exact: false }),
    ).toBeVisible();
    await captureDemo(page, "admin-activity");
    await page.getByRole("button", { name: "Salir", exact: true }).click();
    await login(page, "outsider");
    await expect(page.getByText("Manual público", { exact: true })).toHaveCount(
        0,
    );
    await expect(page.getByRole("combobox", { name: "Espacio" })).toHaveValue(
        data.other_tenant_id,
    );
    const result = await request.get(
        `/v1/tenants/${data.tenant_id}/documents`,
        {
            headers: {
                Authorization: `Bearer ${data.accounts.outsider.access_token}`,
            },
        },
    );
    expect(result.status()).toBe(403);
    await page.reload();
    await expect(page.getByLabel("Credencial de acceso")).toBeVisible();
});
