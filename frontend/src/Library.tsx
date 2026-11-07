import { useEffect, useState } from "react";
import { ApiClient, errorMessage } from "./api";
import type { Document, Membership } from "./types";
import { roleLabel } from "./types";
import { DocumentDetail } from "./DocumentDetail";
import { UploadForm } from "./UploadForm";
export function Library({ api, space }: { api: ApiClient; space: Membership }) {
    const [selected, setSelected] = useState<string | null>(null);
    const [upload, setUpload] = useState(false);
    const [documents, setDocuments] = useState<Document[]>([]);
    const [offset, setOffset] = useState(0);
    const [revision, setRevision] = useState(0);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");
    useEffect(() => {
        const controller = new AbortController();
        setLoading(true);
        setError("");
        setDocuments([]);
        api.request<Document[]>(
            `/v1/tenants/${space.tenant_id}/documents?limit=50&offset=${offset}`,
            { signal: controller.signal },
        )
            .then((value) => {
                if (!controller.signal.aborted) setDocuments(value);
            })
            .catch((e) => {
                if (!controller.signal.aborted) setError(errorMessage(e));
            })
            .finally(() => {
                if (!controller.signal.aborted) setLoading(false);
            });
        return () => controller.abort();
    }, [api, space.tenant_id, offset, revision]);
    return (
        <>
            <div className="page-heading">
                <div>
                    <p className="eyebrow">TU ESPACIO DE CONOCIMIENTO</p>
                    <h1>Biblioteca</h1>
                    <p className="muted">
                        Los documentos de tu equipo, en un solo lugar.
                    </p>
                </div>
                <div className="toolbar">
                    {space.role !== "viewer" && (
                        <button
                            className="primary"
                            onClick={() => setUpload(true)}
                        >
                            + Subir documento
                        </button>
                    )}
                    <button
                        className="secondary"
                        onClick={() => setRevision((v) => v + 1)}
                        disabled={loading}
                    >
                        Actualizar
                    </button>
                </div>
            </div>
            <div className="notice">
                <span className="notice-symbol">↗</span>
                <div>
                    <strong>Información con origen</strong>
                    <p>
                        Consulta los documentos disponibles para tu rol. Cada
                        versión conserva sus referencias.
                    </p>
                </div>
            </div>
            <section className="panel" aria-label="Documentos disponibles">
                <div className="panel-heading">
                    <h2>Documentos del espacio</h2>
                    <span className="subtle">
                        {loading
                            ? "Cargando…"
                            : `${documents.length} en esta página`}
                    </span>
                </div>
                {error && (
                    <p role="alert" className="error">
                        {error}
                    </p>
                )}
                {loading && (
                    <div className="empty" role="status">
                        Cargando documentos…
                    </div>
                )}
                {!loading && !error && documents.length === 0 && (
                    <div className="empty">
                        <span className="empty-icon">▤</span>
                        <h3>Todo empieza con un documento</h3>
                        <p>
                            Aún no hay documentos disponibles en este espacio
                            para tu rol.
                        </p>
                    </div>
                )}
                {!loading && documents.length > 0 && (
                    <div className="table-wrap">
                        <table>
                            <thead>
                                <tr>
                                    <th>Documento</th>
                                    <th>Acceso</th>
                                    <th>Versión activa</th>
                                </tr>
                            </thead>
                            <tbody>
                                {documents.map((doc) => (
                                    <tr key={doc.id}>
                                        <td>
                                            <div className="document-name">
                                                <span className="doc-icon">
                                                    ▤
                                                </span>
                                                <div>
                                                    <button
                                                        className="document-link"
                                                        onClick={() =>
                                                            setSelected(doc.id)
                                                        }
                                                    >
                                                        {doc.title}
                                                    </button>
                                                    <small>
                                                        {new Date(
                                                            doc.created_at,
                                                        ).toLocaleDateString(
                                                            "es-ES",
                                                        )}
                                                    </small>
                                                </div>
                                            </div>
                                        </td>
                                        <td>
                                            <span className="badge">
                                                {roleLabel[doc.required_role]}
                                            </span>
                                        </td>
                                        <td>
                                            {doc.active_version ? (
                                                `v${doc.active_version}`
                                            ) : (
                                                <span className="subtle">
                                                    Sin versión publicada
                                                </span>
                                            )}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
                <div className="pagination">
                    <button
                        className="quiet"
                        disabled={!offset || loading}
                        onClick={() => setOffset((v) => Math.max(0, v - 50))}
                    >
                        ← Anterior
                    </button>
                    <span>Página {offset / 50 + 1}</span>
                    <button
                        className="quiet"
                        disabled={
                            documents.length < 50 || loading || offset >= 10000
                        }
                        onClick={() => setOffset((v) => v + 50)}
                    >
                        Siguiente →
                    </button>
                </div>
            </section>
            {upload && (
                <UploadForm
                    api={api}
                    space={space}
                    onClose={() => setUpload(false)}
                    onUploaded={(version) => {
                        setUpload(false);
                        setSelected(version.document_id);
                        setRevision((v) => v + 1);
                    }}
                />
            )}
            {selected && (
                <DocumentDetail
                    api={api}
                    space={space}
                    documentId={selected}
                    onClose={() => {
                        setSelected(null);
                        setRevision((v) => v + 1);
                    }}
                    onChanged={() => setRevision((v) => v + 1)}
                />
            )}
        </>
    );
}
