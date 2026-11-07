import { test, expect } from "@playwright/test";
import type { Page } from "@playwright/test";
const tenant = "11111111-1111-4111-8111-111111111111";
const doc = {
    id: "document",
    title: "Manual de equipo",
    required_role: "viewer",
    active_version: 1,
    created_at: "2026-11-07",
};
const version = {
    id: "version",
    document_id: "document",
    version: 1,
    filename: "manual.pdf",
    size_bytes: 200,
    status: "ready",
    error_code: null,
    chunk_count: 1,
    created_at: "2026-11-07",
    parser_version: "ocr-v2",
};
async function login(page: Page, role = "editor") {
    await page.route("**/v1/me", (r) =>
        r.fulfill({
            json: {
                user_id: "user",
                display_name: "Elena",
                memberships: [
                    { tenant_id: tenant, tenant_name: "Equipo", role },
                ],
            },
        }),
    );
    await page.route("**/documents?*", (r) => r.fulfill({ json: [doc] }));
    await page.route("**/documents/document", (r) => r.fulfill({ json: doc }));
    await page.route("**/documents/document/versions?*", (r) =>
        r.fulfill({ json: [version] }),
    );
    await page.goto("/app/");
    await page.getByLabel("Credencial de acceso").fill("synthetic");
    await page.getByRole("button", { name: "Entrar al espacio" }).click();
    await expect(
        page.getByRole("button", { name: "Manual de equipo" }),
    ).toBeVisible();
}
test("readers see extracted source references but cannot upload", async ({
    page,
}) => {
    await login(page, "viewer");
    await expect(
        page.getByRole("button", { name: "Subir documento" }),
    ).toHaveCount(0);
    await page.route("**/documents/document/chunks?*", (r) =>
        r.fulfill({
            json: [
                {
                    id: "chunk",
                    content:
                        "Vacaciones: veinte días. <script>alert(1)</script>",
                    kind: "text",
                    locator: { format: "pdf", page: 3, method: "ocr" },
                },
            ],
        }),
    );
    await page.getByRole("button", { name: "Manual de equipo" }).click();
    await expect(
        page.getByRole("button", { name: "Añadir versión" }),
    ).toHaveCount(0);
    await page.getByRole("button", { name: "Ver texto v1" }).click();
    await expect(page.getByText("PDF · Página 3 · OCR")).toBeVisible();
    await expect(
        page.getByText("Vacaciones: veinte días. <script>alert(1)</script>"),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
});
test("upload retry keeps idempotency key and follows processing to ready", async ({
    page,
}) => {
    await login(page);
    const keys: string[] = [];
    let polls = 0;
    await page.route(`**/tenants/${tenant}/documents`, async (r) => {
        keys.push(r.request().headers()["idempotency-key"]);
        expect(r.request().postDataBuffer()?.toString()).toContain(
            "manual.pdf",
        );
        await r.fulfill({
            status: keys.length === 1 ? 503 : 202,
            json:
                keys.length === 1
                    ? { detail: "private" }
                    : { ...version, status: "pending" },
        });
    });
    await page.route("**/documents/document/versions?*", (r) =>
        r.fulfill({
            json: [
                { ...version, status: ++polls >= 2 ? "ready" : "processing" },
            ],
        }),
    );
    await page.getByRole("button", { name: "Subir documento" }).click();
    await page.getByLabel("Título", { exact: true }).fill("Manual nuevo");
    await page.getByLabel("Archivo PDF o DOCX").setInputFiles({
        name: "manual.pdf",
        mimeType: "application/pdf",
        buffer: Buffer.from("%PDF-1.4 synthetic"),
    });
    await page.getByRole("button", { name: "Enviar documento" }).click();
    await expect(page.getByRole("alert")).toContainText("servicio");
    await page.getByRole("button", { name: "Enviar documento" }).click();
    await expect(
        page.getByRole("dialog", { name: "Detalle del documento" }),
    ).toBeVisible();
    await expect(page.getByText("Procesado", { exact: true })).toBeVisible({
        timeout: 8000,
    });
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
});
test("file limits prevent requests and editor cannot assign admin access", async ({
    page,
}) => {
    await login(page);
    await page.getByRole("button", { name: "Subir documento" }).click();
    await expect(
        page.getByLabel("Acceso mínimo").locator('option[value="admin"]'),
    ).toHaveCount(0);
    await page.getByLabel("Título", { exact: true }).fill("Archivo grande");
    await page.getByLabel("Archivo PDF o DOCX").setInputFiles({
        name: "large.pdf",
        mimeType: "application/pdf",
        buffer: Buffer.alloc(10 * 1024 * 1024 + 1),
    });
    await page.getByRole("button", { name: "Enviar documento" }).click();
    await expect(page.getByRole("alert")).toContainText("10 MiB");
});
test("denied detail removes previously visible content", async ({ page }) => {
    await login(page);
    await page.getByRole("button", { name: "Manual de equipo" }).click();
    await expect(
        page.getByRole("heading", { name: "Manual de equipo" }),
    ).toBeVisible();
    await page.route("**/documents/document", (r) =>
        r.fulfill({ status: 404, json: { detail: "private" } }),
    );
    await page.getByRole("button", { name: "Actualizar estado" }).click();
    await expect(page.getByRole("alert")).toContainText(
        "ya no está disponible",
    );
    await expect(page.getByRole("dialog").getByText("manual.pdf")).toHaveCount(
        0,
    );
});
