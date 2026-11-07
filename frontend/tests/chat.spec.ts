import { test, expect } from "@playwright/test";
const id = "11111111-1111-4111-8111-111111111111";
const frame = (event: string, data: object) =>
    `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const answer = {
    request_id: id,
    status: "answered",
    answer: "Corresponden veinte días. [1]",
    claims: [
        {
            text: "Corresponden veinte días.",
            citations: [
                {
                    source_id: id,
                    document_id: id,
                    version_id: id,
                    version: 1,
                    title: "Política de vacaciones",
                    quote: "Vacaciones: veinte días.",
                    locator: { format: "pdf", page: 3, method: "ocr" },
                },
            ],
        },
    ],
    reason: null,
    model: "test",
};
test.beforeEach(async ({ page }) => {
    await page.route("**/v1/me", (r) =>
        r.fulfill({
            json: {
                user_id: "user",
                display_name: "Elena",
                memberships: [
                    { tenant_id: id, tenant_name: "Equipo", role: "viewer" },
                ],
            },
        }),
    );
    await page.route("**/documents?*", (r) => r.fulfill({ json: [] }));
    await page.goto("/app/");
    await page.getByLabel("Credencial de acceso").fill("synthetic");
    await page.getByRole("button", { name: "Entrar al espacio" }).click();
    await page.getByRole("button", { name: "Consultas", exact: true }).click();
});
test("answer has readable sources and is cleared on changing view", async ({
    page,
}) => {
    await page.route("**/answers/stream", (r) =>
        r.fulfill({
            contentType: "text/event-stream",
            body:
                frame("progress", { request_id: id }) +
                frame("answer", answer) +
                frame("done", { request_id: id }),
        }),
    );
    await page.getByLabel("Tu pregunta").fill("¿Cuántos días?");
    await page.getByRole("button", { name: "Consultar →" }).click();
    await expect(page.getByText("Corresponden veinte días. [1]")).toBeVisible();
    await page.getByText("Política de vacaciones").click();
    await expect(page.getByText("Vacaciones: veinte días.")).toBeVisible();
    await page.getByRole("button", { name: "Biblioteca", exact: true }).click();
    await page.getByRole("button", { name: "Consultas", exact: true }).click();
    await expect(page.getByText("Corresponden veinte días. [1]")).toHaveCount(
        0,
    );
});
test("incomplete answer is hidden and cancellation recovers the composer", async ({
    page,
}) => {
    await page.route("**/answers/stream", (r) =>
        r.fulfill({
            contentType: "text/event-stream",
            body: frame("answer", answer),
        }),
    );
    await page.getByLabel("Tu pregunta").fill("Una pregunta");
    await page.getByRole("button", { name: "Consultar →" }).click();
    await expect(page.getByRole("alert")).toContainText("interrumpió");
    await expect(page.getByText("Corresponden veinte días. [1]")).toHaveCount(
        0,
    );
    let release!: () => void;
    const waiting = new Promise<void>((resolve) => {
        release = resolve;
    });
    await page.route("**/answers/stream", async (r) => {
        await waiting;
        await r.abort().catch(() => {});
    });
    await page.getByLabel("Tu pregunta").fill("Otra pregunta");
    await page.getByRole("button", { name: "Consultar →" }).click();
    await page.getByRole("button", { name: "Cancelar consulta" }).click();
    await expect(page.getByRole("alert").last()).toContainText("cancelada");
    release();
});
test("SSE credential revocation closes the session", async ({ page }) => {
    await page.route("**/answers/stream", (r) =>
        r.fulfill({
            contentType: "text/event-stream",
            body: frame("error", {
                request_id: id,
                status_code: 401,
                detail: "private",
            }),
        }),
    );
    await page.getByLabel("Tu pregunta").fill("Pregunta");
    await page.getByRole("button", { name: "Consultar →" }).click();
    await expect(page.getByLabel("Credencial de acceso")).toBeVisible();
    await expect(page.getByRole("alert")).toContainText("caducado");
});
