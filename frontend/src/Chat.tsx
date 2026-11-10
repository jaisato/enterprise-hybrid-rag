import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ApiClient, ApiError, errorMessage } from "./api";
import { DocumentDetail } from "./DocumentDetail";
import { readAnswer, StreamError } from "./stream";
import type { Answer, Citation, Membership } from "./types";
import { sourceLabel } from "./types";
interface Turn {
    id: string;
    question: string;
    answer?: Answer;
    error?: string;
}
export function Chat({ api, space }: { api: ApiClient; space: Membership }) {
    const [question, setQuestion] = useState("");
    const [turns, setTurns] = useState<Turn[]>([]);
    const [status, setStatus] = useState("");
    const [source, setSource] = useState<Citation | null>(null);
    const active = useRef<AbortController | null>(null);
    const bottom = useRef<HTMLDivElement>(null);
    useEffect(
        () => () => {
            active.current?.abort();
            active.current = null;
        },
        [],
    );
    useEffect(() => {
        bottom.current?.scrollIntoView({ block: "nearest" });
    }, [turns, status]);
    async function submit(event: FormEvent) {
        event.preventDefault();
        if (active.current || !question.trim()) return;
        const query = question.trim(),
            id = crypto.randomUUID(),
            controller = new AbortController();
        active.current = controller;
        setTurns((old) => [...old.slice(-19), { id, question: query }]);
        setQuestion("");
        setStatus("Buscando fuentes…");
        const timeout = setTimeout(() => controller.abort(), 120000);
        try {
            const response = await api.fetch(
                `/v1/tenants/${space.tenant_id}/answers/stream`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ query }),
                    signal: controller.signal,
                },
            );
            const answer = await readAnswer(response, () => {
                if (active.current === controller)
                    setStatus("Preparando la respuesta…");
            });
            if (active.current === controller)
                setTurns((old) =>
                    old.map((turn) =>
                        turn.id === id ? { ...turn, answer } : turn,
                    ),
                );
        } catch (e) {
            if (e instanceof ApiError && e.status === 401) api.expire();
            if (active.current === controller)
                setTurns((old) =>
                    old.map((turn) =>
                        turn.id === id
                            ? {
                                  ...turn,
                                  error: controller.signal.aborted
                                      ? "Consulta cancelada."
                                      : e instanceof StreamError
                                        ? e.message
                                        : errorMessage(e),
                              }
                            : turn,
                    ),
                );
        } finally {
            clearTimeout(timeout);
            if (active.current === controller) {
                active.current = null;
                setStatus("");
            }
        }
    }
    function clear() {
        active.current?.abort();
        active.current = null;
        setStatus("");
        setTurns([]);
        setQuestion("");
        setSource(null);
    }
    return (
        <>
            <div className="page-heading">
                <div>
                    <p className="eyebrow">RESPUESTAS CON CONTEXTO</p>
                    <h1>Pregunta a tu espacio</h1>
                    <p className="muted">
                        Encuentra respuestas en los documentos a los que tienes
                        acceso.
                    </p>
                </div>
                {turns.length > 0 && (
                    <button className="secondary" onClick={clear}>
                        Nueva consulta
                    </button>
                )}
            </div>
            <section className="chat-panel panel" aria-label="Conversación">
                <div
                    className="chat-messages"
                    aria-live="polite"
                    aria-relevant="additions text"
                >
                    {!turns.length && (
                        <div className="chat-welcome">
                            <span className="chat-emblem">✳</span>
                            <h2>Tu próxima respuesta empieza aquí.</h2>
                            <p>
                                Pregunta con naturalidad. Cada respuesta incluye
                                las fuentes que la respaldan.
                            </p>
                            <div className="suggestions">
                                {[
                                    "¿Cuál es la política de vacaciones?",
                                    "¿Cómo solicito soporte interno?",
                                    "Resume el proceso de incorporación.",
                                ].map((text) => (
                                    <button
                                        className="secondary"
                                        key={text}
                                        onClick={() => setQuestion(text)}
                                    >
                                        {text} ↗
                                    </button>
                                ))}
                            </div>
                        </div>
                    )}
                    {turns.map((turn) => (
                        <article className="chat-turn" key={turn.id}>
                            <p className="question">{turn.question}</p>
                            {turn.error && (
                                <p role="alert" className="error">
                                    {turn.error}
                                </p>
                            )}
                            {turn.answer && (
                                <div className="answer">
                                    <div className="answer-label">
                                        ✳ Archivo{" "}
                                        {turn.answer.status === "answered" &&
                                            turn.answer.mode ===
                                                "extractive" && (
                                                <span className="badge">
                                                    Extractos literales
                                                </span>
                                            )}
                                        {turn.answer.status === "abstained" && (
                                            <span className="badge">
                                                Sin evidencia suficiente
                                            </span>
                                        )}
                                    </div>
                                    <p className="preserve-text">
                                        {turn.answer.answer}
                                    </p>
                                    {turn.answer.claims.length > 0 && (
                                        <section
                                            className="citations"
                                            aria-label="Fuentes de la respuesta"
                                        >
                                            <h3>Fuentes consultadas</h3>
                                            {turn.answer.claims.map(
                                                (claim, index) => (
                                                    <div
                                                        className="claim-sources"
                                                        key={index}
                                                    >
                                                        {claim.citations.map(
                                                            (citation, j) => (
                                                                <details
                                                                    key={`${citation.source_id}:${j}`}
                                                                >
                                                                    <summary>
                                                                        <span className="citation-number">
                                                                            {index +
                                                                                1}
                                                                        </span>
                                                                        <strong>
                                                                            {
                                                                                citation.title
                                                                            }
                                                                        </strong>
                                                                        <small>
                                                                            v
                                                                            {
                                                                                citation.version
                                                                            }{" "}
                                                                            ·{" "}
                                                                            {sourceLabel(
                                                                                citation.locator,
                                                                            )}
                                                                        </small>
                                                                    </summary>
                                                                    <blockquote>
                                                                        {
                                                                            citation.quote
                                                                        }
                                                                    </blockquote>
                                                                    <button
                                                                        className="quiet"
                                                                        onClick={() =>
                                                                            setSource(
                                                                                citation,
                                                                            )
                                                                        }
                                                                    >
                                                                        Ver
                                                                        documento
                                                                        y
                                                                        contexto
                                                                        →
                                                                    </button>
                                                                </details>
                                                            ),
                                                        )}
                                                    </div>
                                                ),
                                            )}
                                        </section>
                                    )}
                                </div>
                            )}
                        </article>
                    ))}
                    {status && (
                        <p role="status" className="chat-progress">
                            <span className="security-dot" />
                            {status}
                        </p>
                    )}
                    <div ref={bottom} />
                </div>
                <form className="composer" onSubmit={submit}>
                    <label className="sr-only" htmlFor="question">
                        Tu pregunta
                    </label>
                    <textarea
                        id="question"
                        placeholder="¿Qué necesitas saber?"
                        rows={2}
                        maxLength={1000}
                        value={question}
                        onChange={(e) => setQuestion(e.target.value)}
                        required
                    />
                    <div className="composer-footer">
                        <span>
                            {question.length}/1000 · Cada pregunta es
                            independiente.
                        </span>
                        {status ? (
                            <button
                                className="secondary"
                                type="button"
                                onClick={() => active.current?.abort()}
                            >
                                Cancelar consulta
                            </button>
                        ) : (
                            <button
                                className="primary"
                                disabled={!question.trim()}
                            >
                                Consultar →
                            </button>
                        )}
                    </div>
                </form>
            </section>
            <p className="chat-footnote">
                Consulta las citas para ver el contexto de cada respuesta. El
                historial solo se conserva en esta vista.
            </p>
            {source && (
                <DocumentDetail
                    key={`${source.document_id}:${source.version}`}
                    api={api}
                    space={space}
                    documentId={source.document_id}
                    initialVersion={source.version}
                    onClose={() => setSource(null)}
                    onChanged={() => {}}
                />
            )}
        </>
    );
}
