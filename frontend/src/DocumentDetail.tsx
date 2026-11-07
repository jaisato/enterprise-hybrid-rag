import { useEffect, useState } from "react";
import { ApiClient, errorMessage } from "./api";
import { Dialog } from "./Dialog";
import { UploadForm } from "./UploadForm";
import type { Chunk, Document, Membership, Version } from "./types";
import { sourceLabel, statusLabel } from "./types";
const extractionErrors: Record<string, string> = {
    invalid_document: "No se ha podido leer el archivo.",
    encrypted_document: "El documento está protegido con contraseña.",
    no_extractable_text: "No se encontró texto legible.",
    document_limit: "El documento supera los límites de procesamiento.",
    parser_timeout: "El procesamiento tardó demasiado.",
    parser_failed: "No se pudo extraer el texto.",
    lease_expired: "Se volverá a intentar el procesamiento.",
};
function Chunks({
    api,
    path,
    version,
}: {
    api: ApiClient;
    path: string;
    version: number;
}) {
    const [chunks, setChunks] = useState<Chunk[]>([]);
    const [offset, setOffset] = useState(0);
    const [error, setError] = useState("");
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        const controller = new AbortController();
        setLoading(true);
        setChunks([]);
        setError("");
        api.request<Chunk[]>(
            `${path}/chunks?version=${version}&limit=20&offset=${offset}`,
            { signal: controller.signal },
        )
            .then((value) => {
                if (!controller.signal.aborted) setChunks(value);
            })
            .catch((e) => {
                if (!controller.signal.aborted) setError(errorMessage(e));
            })
            .finally(() => {
                if (!controller.signal.aborted) setLoading(false);
            });
        return () => controller.abort();
    }, [api, path, version, offset]);
    return (
        <section className="source-text" aria-label="Texto extraído">
            {loading && <p role="status">Cargando texto…</p>}
            {error && (
                <p className="error" role="alert">
                    {error}
                </p>
            )}
            {chunks.map((chunk) => (
                <article className="source-block" key={chunk.id}>
                    <p className="eyebrow">{sourceLabel(chunk.locator)}</p>
                    <p className="preserve-text">{chunk.content}</p>
                </article>
            ))}
            <div className="pagination">
                <button
                    className="quiet"
                    disabled={!offset || loading}
                    onClick={() => setOffset((v) => Math.max(0, v - 20))}
                >
                    Texto anterior
                </button>
                <span>
                    Fragmentos {offset + 1}–{offset + chunks.length}
                </span>
                <button
                    className="quiet"
                    disabled={chunks.length < 20 || loading}
                    onClick={() => setOffset((v) => v + 20)}
                >
                    Más texto
                </button>
            </div>
        </section>
    );
}
export function DocumentDetail({
    api,
    space,
    documentId,
    onClose,
    onChanged,
    initialVersion,
}: {
    api: ApiClient;
    space: Membership;
    documentId: string;
    initialVersion?: number;
    onClose: () => void;
    onChanged: () => void;
}) {
    const [document, setDocument] = useState<Document | null>(null);
    const [versions, setVersions] = useState<Version[]>([]);
    const [selected, setSelected] = useState<number | null>(
        initialVersion ?? null,
    );
    const [revision, setRevision] = useState(0);
    const [offset, setOffset] = useState(0);
    const [error, setError] = useState("");
    const [upload, setUpload] = useState(false);
    const [loading, setLoading] = useState(true);
    const path = `/v1/tenants/${space.tenant_id}/documents/${documentId}`;
    useEffect(() => {
        const controller = new AbortController();
        let timer: ReturnType<typeof setTimeout>;
        const deadline = Date.now() + 120000;
        setError("");
        setLoading(true);
        setDocument(null);
        setVersions([]);
        setSelected(initialVersion ?? null);
        async function load() {
            try {
                const [doc, rows] = await Promise.all([
                    api.request<Document>(path, { signal: controller.signal }),
                    api.request<Version[]>(
                        `${path}/versions?limit=50&offset=${offset}`,
                        { signal: controller.signal },
                    ),
                ]);
                if (controller.signal.aborted) return;
                setDocument(doc);
                setVersions(rows);
                setLoading(false);
                if (
                    rows.some(
                        (v) =>
                            v.status === "pending" || v.status === "processing",
                    ) &&
                    Date.now() < deadline
                )
                    timer = setTimeout(load, 2000);
            } catch (e) {
                if (!controller.signal.aborted) {
                    setDocument(null);
                    setVersions([]);
                    setError(errorMessage(e));
                    setLoading(false);
                }
            }
        }
        void load();
        return () => {
            controller.abort();
            clearTimeout(timer);
        };
    }, [api, path, offset, revision, initialVersion]);
    return (
        <>
            <Dialog title="Detalle del documento" onClose={onClose}>
                {loading && (
                    <p role="status" className="empty">
                        Cargando versiones…
                    </p>
                )}
                {error && (
                    <p className="error" role="alert">
                        {error}
                    </p>
                )}
                {document && (
                    <div className="document-details">
                        <h3>{document.title}</h3>
                        <p className="muted">
                            Versión activa:{" "}
                            {document.active_version
                                ? `v${document.active_version}`
                                : "todavía no publicada"}
                        </p>
                        <div className="toolbar">
                            <button
                                className="secondary"
                                onClick={() => {
                                    setRevision((v) => v + 1);
                                    onChanged();
                                }}
                            >
                                Actualizar estado
                            </button>
                            {space.role !== "viewer" && (
                                <button
                                    className="primary"
                                    onClick={() => setUpload(true)}
                                >
                                    Añadir versión
                                </button>
                            )}
                        </div>
                        {versions.length === 0 && (
                            <p className="empty">
                                Este documento todavía no tiene versiones.
                            </p>
                        )}
                        <ul className="version-list">
                            {versions.map((version) => (
                                <li key={version.id}>
                                    <div>
                                        <strong>
                                            v{version.version} ·{" "}
                                            {version.filename}
                                        </strong>
                                        <small>
                                            {(
                                                version.size_bytes / 1024
                                            ).toFixed(0)}{" "}
                                            KiB · {version.chunk_count}{" "}
                                            fragmentos
                                        </small>
                                        {version.error_code && (
                                            <p className="error">
                                                {extractionErrors[
                                                    version.error_code
                                                ] ??
                                                    "No se pudo completar la extracción."}
                                            </p>
                                        )}
                                    </div>
                                    <div>
                                        <span
                                            className={`badge status-${version.status}`}
                                        >
                                            {statusLabel[version.status]}
                                        </span>
                                        {version.status === "ready" && (
                                            <button
                                                className="quiet"
                                                onClick={() =>
                                                    setSelected(version.version)
                                                }
                                            >
                                                Ver texto v{version.version}
                                            </button>
                                        )}
                                    </div>
                                </li>
                            ))}
                        </ul>
                        <div className="pagination">
                            <button
                                className="quiet"
                                disabled={!offset || loading}
                                onClick={() =>
                                    setOffset((v) => Math.max(0, v - 50))
                                }
                            >
                                Versiones anteriores
                            </button>
                            <button
                                className="quiet"
                                disabled={
                                    versions.length < 50 ||
                                    loading ||
                                    offset >= 10000
                                }
                                onClick={() => setOffset((v) => v + 50)}
                            >
                                Más versiones
                            </button>
                        </div>
                        {selected !== null && (
                            <>
                                <h3>Texto de la versión {selected}</h3>
                                <Chunks
                                    key={selected}
                                    api={api}
                                    path={path}
                                    version={selected}
                                />
                            </>
                        )}
                    </div>
                )}
            </Dialog>
            {upload && (
                <UploadForm
                    api={api}
                    space={space}
                    documentId={documentId}
                    onClose={() => setUpload(false)}
                    onUploaded={() => {
                        setUpload(false);
                        setRevision((v) => v + 1);
                        onChanged();
                    }}
                />
            )}
        </>
    );
}
