export type Role = "viewer" | "editor" | "admin";
export const roleLabel: Record<Role, string> = {
    viewer: "Lector",
    editor: "Editor",
    admin: "Administrador",
};
export interface Membership {
    tenant_id: string;
    tenant_name: string;
    role: Role;
}
export interface Identity {
    user_id: string;
    display_name: string;
    memberships: Membership[];
}
export interface Document {
    id: string;
    title: string;
    required_role: Role;
    active_version: number | null;
    created_at: string;
}
export interface Version {
    id: string;
    document_id: string;
    version: number;
    filename: string;
    size_bytes: number;
    status: "pending" | "processing" | "ready" | "failed";
    error_code: string | null;
    chunk_count: number;
    created_at: string;
    parser_version: string | null;
}
export interface Locator {
    format: "pdf" | "docx";
    page?: number | null;
    paragraph?: number | null;
    section?: string | null;
    table?: number | null;
    row?: number | null;
    method: "native" | "ocr";
    image?: number | null;
    confidence?: number | null;
}
export interface Chunk {
    id: string;
    content: string;
    kind: "text" | "table";
    locator: Locator;
}
export const statusLabel: Record<Version["status"], string> = {
    pending: "En cola",
    processing: "Extrayendo texto",
    ready: "Procesado",
    failed: "Error de extracción",
};
export function sourceLabel(locator: Locator): string {
    return [
        locator.format.toUpperCase(),
        locator.page && `Página ${locator.page}`,
        locator.paragraph && `Párrafo ${locator.paragraph}`,
        locator.table && `Tabla ${locator.table}`,
        locator.section,
        locator.method === "ocr" && "OCR",
    ]
        .filter(Boolean)
        .join(" · ");
}
export interface Citation {
    source_id: string;
    document_id: string;
    version_id: string;
    version: number;
    title: string;
    locator: Locator;
    quote: string;
}
export interface AnswerClaim {
    text: string;
    citations: Citation[];
}
export interface Answer {
    mode?: "extractive" | "abstractive";
    request_id: string;
    status: "answered" | "abstained";
    answer: string;
    claims: AnswerClaim[];
    reason: string | null;
    model: string | null;
}
