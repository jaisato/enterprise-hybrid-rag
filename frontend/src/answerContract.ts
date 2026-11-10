import type { Answer, Citation } from "./types";
const record = (value: unknown): value is Record<string, unknown> =>
    typeof value === "object" && value !== null && !Array.isArray(value);
const uuid = (value: unknown): value is string =>
    typeof value === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
        value,
    );
function citation(value: unknown): value is Citation {
    if (
        !record(value) ||
        !uuid(value.source_id) ||
        !uuid(value.document_id) ||
        !uuid(value.version_id) ||
        !Number.isInteger(value.version) ||
        Number(value.version) < 1 ||
        typeof value.title !== "string" ||
        typeof value.quote !== "string" ||
        !record(value.locator)
    )
        return false;
    const locator = value.locator;
    if (
        (locator.format !== "pdf" && locator.format !== "docx") ||
        (locator.method !== "ocr" && locator.method !== "native")
    )
        return false;
    return (
        ["page", "paragraph", "table", "row", "image"].every(
            (key) =>
                locator[key] == null ||
                (Number.isInteger(locator[key]) && Number(locator[key]) > 0),
        ) &&
        (locator.section == null || typeof locator.section === "string")
    );
}
export function validAnswer(value: unknown): value is Answer {
    if (
        !record(value) ||
        !uuid(value.request_id) ||
        (value.status !== "answered" && value.status !== "abstained") ||
        (value.mode !== undefined &&
            value.mode !== "extractive" &&
            value.mode !== "abstractive") ||
        typeof value.answer !== "string" ||
        !Array.isArray(value.claims) ||
        value.claims.length > 6
    )
        return false;
    if (value.status === "abstained") return value.claims.length === 0;
    return (
        value.claims.length > 0 &&
        value.claims.every(
            (claim) =>
                record(claim) &&
                typeof claim.text === "string" &&
                Array.isArray(claim.citations) &&
                claim.citations.length > 0 &&
                claim.citations.length <= 4 &&
                claim.citations.every(citation),
        )
    );
}
