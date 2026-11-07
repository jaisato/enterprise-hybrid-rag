import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ApiClient, errorMessage } from "./api";
import { Dialog } from "./Dialog";
import type { Membership, Role, Version } from "./types";
import { roleLabel } from "./types";
export function UploadForm({
    api,
    space,
    documentId,
    onClose,
    onUploaded,
}: {
    api: ApiClient;
    space: Membership;
    documentId?: string;
    onClose: () => void;
    onUploaded: (version: Version) => void;
}) {
    const [title, setTitle] = useState("");
    const [role, setRole] = useState<Role>("viewer");
    const [file, setFile] = useState<File | null>(null);
    const [error, setError] = useState("");
    const [busy, setBusy] = useState(false);
    const key = useRef(crypto.randomUUID());
    const controller = useRef<AbortController | null>(null);
    useEffect(() => () => controller.current?.abort(), []);
    const change = () => {
        key.current = crypto.randomUUID();
        setError("");
    };
    async function upload(event: FormEvent) {
        event.preventDefault();
        setError("");
        if (!file || !/\.(pdf|docx)$/i.test(file.name)) {
            setError("Selecciona un documento PDF o DOCX.");
            return;
        }
        if (file.size > 10 * 1024 * 1024) {
            setError("El archivo supera los 10 MiB permitidos.");
            return;
        }
        if (!documentId && !title.trim()) {
            setError("Escribe un título para el documento.");
            return;
        }
        setBusy(true);
        controller.current = new AbortController();
        const signal = controller.current.signal;
        const data = new FormData();
        data.set(
            "file",
            new File([file], file.name, {
                type: /\.pdf$/i.test(file.name)
                    ? "application/pdf"
                    : "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            }),
        );
        if (!documentId) {
            data.set("title", title.trim());
            data.set("required_role", role);
        }
        try {
            const version = await api.request<Version>(
                `/v1/tenants/${space.tenant_id}/documents${documentId ? `/${documentId}/versions` : ""}`,
                {
                    method: "POST",
                    body: data,
                    headers: { "Idempotency-Key": key.current },
                    signal,
                },
            );
            if (!signal.aborted) onUploaded(version);
        } catch (e) {
            if (!signal.aborted) setError(errorMessage(e));
        } finally {
            if (!signal.aborted) setBusy(false);
        }
    }
    return (
        <Dialog
            title={documentId ? "Añadir nueva versión" : "Subir documento"}
            onClose={onClose}
        >
            <form className="stack-form" onSubmit={upload}>
                {!documentId && (
                    <>
                        <label>
                            Título
                            <input
                                value={title}
                                maxLength={200}
                                required
                                disabled={busy}
                                onChange={(e) => {
                                    setTitle(e.target.value);
                                    change();
                                }}
                            />
                        </label>
                        <label>
                            Acceso mínimo
                            <select
                                value={role}
                                disabled={busy}
                                onChange={(e) => {
                                    setRole(e.target.value as Role);
                                    change();
                                }}
                            >
                                {(
                                    [
                                        "viewer",
                                        "editor",
                                        ...(space.role === "admin"
                                            ? ["admin"]
                                            : []),
                                    ] as Role[]
                                ).map((r) => (
                                    <option value={r} key={r}>
                                        {roleLabel[r]}
                                    </option>
                                ))}
                            </select>
                        </label>
                    </>
                )}
                <label className="file-picker">
                    Archivo PDF o DOCX
                    <input
                        type="file"
                        accept=".pdf,.docx"
                        required
                        disabled={busy}
                        onChange={(e) => {
                            setFile(e.target.files?.[0] ?? null);
                            change();
                        }}
                    />
                    <span>
                        Hasta 10 MiB. También se admite texto escaneado.
                    </span>
                </label>
                {error && (
                    <p role="alert" className="error">
                        {error}
                    </p>
                )}
                <div className="dialog-actions">
                    <button type="button" className="quiet" onClick={onClose}>
                        Cerrar
                    </button>
                    <button className="primary" disabled={busy}>
                        {busy ? "Enviando documento…" : "Enviar documento"}
                    </button>
                </div>
            </form>
        </Dialog>
    );
}
