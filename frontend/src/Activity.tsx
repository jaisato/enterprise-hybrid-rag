import { useEffect, useRef, useState } from "react";
import { ApiClient, errorMessage } from "./api";
import type { Membership } from "./types";
interface Metrics {
    prepared: number;
    answered: number;
    abstained: number;
    denied: number;
    completed: number;
    reported_tokens: number;
    unknown_usage: number;
    p50_ms: number | null;
    p95_ms: number | null;
    requests_per_minute: number;
    max_concurrent: number;
    in_flight: number;
}
interface AuditEvent {
    id: string;
    occurred_at: string;
    request_id: string;
    action: string;
    outcome: "allowed" | "denied";
    details: {
        status?: string;
        llm_model?: string;
        usage?: { total_tokens: number };
        total_ms?: number;
    };
}
const number = (value: number) => value.toLocaleString("es-ES");
const duration = (value: number | null) =>
    value === null ? "Sin datos" : `${number(Math.round(value))} ms`;
const actions: Record<string, string> = {
    "answers.request": "Preparación de consulta",
    "answers.complete": "Resultado de consulta",
    "documents.list": "Consulta de biblioteca",
    "documents.read": "Lectura de documento",
    "documents.upload": "Subida de documento",
    "versions.list": "Consulta de versiones",
    "versions.read": "Lectura de versión",
    "chunks.read": "Lectura de fragmentos",
    "members.list": "Consulta de miembros",
    "search.query": "Búsqueda",
    "observability.read": "Consulta de actividad",
};
export function Activity({
    api,
    space,
}: {
    api: ApiClient;
    space: Membership;
}) {
    const [metrics, setMetrics] = useState<Metrics | null>(null);
    const [events, setEvents] = useState<AuditEvent[]>([]);
    const [more, setMore] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const active = useRef<AbortController | null>(null);
    const base = `/v1/tenants/${space.tenant_id}`;
    async function load(append = false) {
        active.current?.abort();
        const controller = new AbortController();
        active.current = controller;
        setBusy(true);
        setError("");
        try {
            const before =
                append && events.length
                    ? `&before=${events[events.length - 1]!.id}`
                    : "";
            const [summary, page] = await Promise.all([
                api.request<Metrics>(`${base}/observability`, {
                    signal: controller.signal,
                }),
                api.request<AuditEvent[]>(`${base}/audit?limit=50${before}`, {
                    signal: controller.signal,
                }),
            ]);
            if (active.current !== controller) return;
            setMetrics(summary);
            setEvents((old) => (append ? [...old, ...page] : page));
            setMore(page.length === 50);
        } catch (e) {
            if (active.current === controller) {
                setMetrics(null);
                setEvents([]);
                setMore(false);
                setError(errorMessage(e));
            }
        } finally {
            if (active.current === controller) {
                setBusy(false);
                active.current = null;
            }
        }
    }
    useEffect(() => {
        void load();
        return () => {
            active.current?.abort();
            active.current = null;
        };
    }, [api, space.tenant_id]);
    return (
        <>
            <div className="page-heading">
                <div>
                    <p className="eyebrow">ADMINISTRACIÓN DEL ESPACIO</p>
                    <h1>Actividad y consumo</h1>
                    <p className="muted">
                        Consulta el uso de {space.tenant_name} durante las
                        últimas 24 horas.
                    </p>
                </div>
                <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => void load()}
                >
                    Actualizar actividad
                </button>
            </div>
            {error && (
                <p className="error" role="alert">
                    {error}
                </p>
            )}
            {busy && <p role="status">Cargando actividad…</p>}
            {metrics && (
                <>
                    <div className="metric-grid">
                        {(
                            [
                                ["Consultas preparadas", metrics.prepared],
                                ["Respuestas", metrics.answered],
                                ["Abstenciones", metrics.abstained],
                                ["Tokens registrados", metrics.reported_tokens],
                            ] as const
                        ).map(([label, value]) => (
                            <article className="panel metric" key={label}>
                                <span>{label}</span>
                                <strong>{number(value)}</strong>
                            </article>
                        ))}
                    </div>
                    <section
                        className="panel activity-summary"
                        aria-label="Límites y tiempos"
                    >
                        <div>
                            <h2>Capacidad del espacio</h2>
                            <p>
                                Hasta {metrics.requests_per_minute}{" "}
                                consultas/minuto · {metrics.max_concurrent}{" "}
                                generaciones simultáneas.
                            </p>
                            <p className="muted">
                                {metrics.in_flight} en curso · {metrics.denied}{" "}
                                operaciones denegadas.
                            </p>
                        </div>
                        <div>
                            <h2>Tiempo hasta validación</h2>
                            <p>
                                Mediana: {duration(metrics.p50_ms)} · p95:{" "}
                                {duration(metrics.p95_ms)}
                            </p>
                            <p className="muted">
                                {metrics.unknown_usage} generaciones sin consumo
                                comunicado. Los tokens no incluyen esas
                                cantidades desconocidas.
                            </p>
                            {metrics.prepared > metrics.completed && (
                                <p className="muted">
                                    {metrics.prepared - metrics.completed}{" "}
                                    consultas sin evento final en este periodo.
                                </p>
                            )}
                        </div>
                    </section>
                    <section
                        className="panel activity-log"
                        aria-label="Registro de actividad"
                    >
                        <div className="panel-heading">
                            <h2>Registro del espacio</h2>
                            <p className="muted">
                                Eventos recientes, sin contenido documental.
                            </p>
                        </div>
                        {!events.length && (
                            <p className="empty">Todavía no hay eventos.</p>
                        )}
                        <ol className="event-list">
                            {events.map((event) => (
                                <li key={event.id}>
                                    <div>
                                        <strong>
                                            {actions[event.action] ??
                                                event.action}
                                        </strong>
                                        <time dateTime={event.occurred_at}>
                                            {new Date(
                                                event.occurred_at,
                                            ).toLocaleString("es-ES")}
                                        </time>
                                    </div>
                                    <span
                                        className={`badge ${event.outcome === "denied" ? "denied" : ""}`}
                                    >
                                        {event.outcome === "allowed"
                                            ? "Permitida"
                                            : "Denegada"}
                                    </span>
                                    <details>
                                        <summary>
                                            Ver datos de seguimiento
                                        </summary>
                                        <p className="trace-id">
                                            Petición: {event.request_id}
                                        </p>
                                        {event.details.llm_model && (
                                            <p>
                                                Modelo:{" "}
                                                {event.details.llm_model}
                                            </p>
                                        )}
                                        {event.details.usage && (
                                            <p>
                                                Tokens registrados:{" "}
                                                {number(
                                                    event.details.usage
                                                        .total_tokens,
                                                )}
                                            </p>
                                        )}
                                        {event.details.total_ms !==
                                            undefined && (
                                            <p>
                                                Tiempo:{" "}
                                                {duration(
                                                    event.details.total_ms,
                                                )}
                                            </p>
                                        )}
                                    </details>
                                </li>
                            ))}
                        </ol>
                        {more && events.length < 500 && (
                            <button
                                className="secondary load-events"
                                disabled={busy}
                                onClick={() => void load(true)}
                            >
                                Cargar eventos anteriores
                            </button>
                        )}
                        {events.length >= 500 && (
                            <p className="muted">
                                Se muestran los 500 eventos más recientes de
                                esta consulta.
                            </p>
                        )}
                    </section>
                </>
            )}
        </>
    );
}
