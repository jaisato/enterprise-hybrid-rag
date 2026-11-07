import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ApiClient, errorMessage } from "./api";
import { Library } from "./Library";
import { Chat } from "./Chat";
import { Activity } from "./Activity";
import type { Identity } from "./types";
import { roleLabel } from "./types";
interface Session {
    api: ApiClient;
    identity: Identity;
}
export default function App() {
    const [session, setSession] = useState<Session | null>(null);
    const [view, setView] = useState<"library" | "chat" | "activity">(
        "library",
    );
    const [tenant, setTenant] = useState("");
    const [token, setToken] = useState("");
    const [error, setError] = useState("");
    const [busy, setBusy] = useState(false);
    const active = useRef<ApiClient | null>(null);
    useEffect(() => () => active.current?.close(), []);
    const logout = () => {
        active.current?.close();
        active.current = null;
        setSession(null);
        setTenant("");
        setToken("");
        setView("library");
    };
    async function login(event: FormEvent) {
        event.preventDefault();
        setError("");
        setBusy(true);
        active.current?.close();
        const api = new ApiClient(token.trim(), () => {
            if (active.current !== api) return;
            logout();
            setError("La sesión ha caducado. Vuelve a acceder.");
        });
        active.current = api;
        try {
            const identity = await api.request<Identity>("/v1/me");
            if (active.current !== api) return;
            setSession({ api, identity });
            setTenant(identity.memberships[0]?.tenant_id ?? "");
            setToken("");
        } catch (e) {
            if (active.current === api) {
                api.close();
                active.current = null;
                setError(errorMessage(e));
            }
        } finally {
            setBusy(false);
        }
    }
    if (!session)
        return (
            <main className="login-layout">
                <section className="welcome">
                    <div className="brand">
                        <span className="brand-mark">a</span>archivo
                        <span className="brand-dot">.</span>
                    </div>
                    <div>
                        <p className="eyebrow">CONOCIMIENTO COMPARTIDO</p>
                        <h1>
                            Tu equipo sabe mucho.
                            <br />
                            <em>Encuéntralo aquí.</em>
                        </h1>
                        <p className="welcome-copy">
                            Un espacio para consultar documentos, encontrar
                            respuestas y volver siempre a la fuente.
                        </p>
                        <div className="welcome-tags">
                            <span>Fuentes identificadas</span>
                            <span>Acceso por permisos</span>
                        </div>
                    </div>
                    <p className="welcome-foot">
                        Enterprise Hybrid RAG · Espacio documental
                    </p>
                </section>
                <section className="login-form">
                    <div className="login-card">
                        <p className="eyebrow">BIENVENIDO A TU ESPACIO</p>
                        <h2>Accede a Archivo</h2>
                        <p className="muted">
                            Utiliza la credencial que te ha facilitado tu
                            administrador.
                        </p>
                        <form onSubmit={login}>
                            <label htmlFor="credential">
                                Credencial de acceso
                            </label>
                            <input
                                id="credential"
                                type="password"
                                autoComplete="off"
                                value={token}
                                onChange={(e) => setToken(e.target.value)}
                                required
                                maxLength={256}
                                disabled={busy}
                                spellCheck={false}
                            />
                            {error && (
                                <p role="alert" className="error">
                                    {error}
                                </p>
                            )}
                            <button className="primary full" disabled={busy}>
                                {busy
                                    ? "Verificando acceso…"
                                    : "Entrar al espacio →"}
                            </button>
                        </form>
                        <p className="privacy-note">
                            Tu sesión se cierra al recargar o cerrar esta
                            página. La credencial no se guarda en el navegador.
                        </p>
                    </div>
                </section>
            </main>
        );
    const space = session.identity.memberships.find(
        (m) => m.tenant_id === tenant,
    );
    return (
        <div className="workspace">
            <aside className="sidebar">
                <div className="brand">
                    <span className="brand-mark">a</span>archivo
                    <span className="brand-dot">.</span>
                </div>
                <p className="nav-heading">ESPACIO DE TRABAJO</p>
                <nav aria-label="Principal">
                    <button
                        className={`nav-item ${view === "library" ? "active" : ""}`}
                        aria-current={view === "library" ? "page" : undefined}
                        onClick={() => setView("library")}
                    >
                        <span aria-hidden="true">▤</span>{" "}
                        <span>Biblioteca</span>
                    </button>
                    <button
                        className={`nav-item ${view === "chat" ? "active" : ""}`}
                        aria-current={view === "chat" ? "page" : undefined}
                        onClick={() => setView("chat")}
                    >
                        <span aria-hidden="true">✳</span> <span>Consultas</span>
                    </button>
                    {space?.role === "admin" && (
                        <button
                            className={`nav-item ${view === "activity" ? "active" : ""}`}
                            aria-current={
                                view === "activity" ? "page" : undefined
                            }
                            onClick={() => setView("activity")}
                        >
                            <span aria-hidden="true">◷</span>{" "}
                            <span>Actividad</span>
                        </button>
                    )}
                </nav>
                <div className="sidebar-bottom">
                    <span className="security-dot" /> Acceso según tus permisos
                </div>
            </aside>
            <div className="workspace-body">
                <header className="topbar">
                    <label className="space-picker">
                        Espacio
                        <select
                            aria-label="Espacio"
                            value={tenant}
                            onChange={(e) => {
                                setTenant(e.target.value);
                                setView("library");
                            }}
                        >
                            {session.identity.memberships.map((m) => (
                                <option value={m.tenant_id} key={m.tenant_id}>
                                    {m.tenant_name}
                                </option>
                            ))}
                        </select>
                    </label>
                    <div className="account">
                        <span className="avatar">
                            {session.identity.display_name[0]?.toUpperCase()}
                        </span>
                        <div>
                            <strong>{session.identity.display_name}</strong>
                            <small>
                                {space ? roleLabel[space.role] : "Sin espacio"}
                            </small>
                        </div>
                        <button className="quiet" onClick={logout}>
                            Salir
                        </button>
                    </div>
                </header>
                <main
                    className="content"
                    key={`${session.identity.user_id}:${tenant}`}
                >
                    {space ? (
                        view === "activity" && space.role === "admin" ? (
                            <Activity api={session.api} space={space} />
                        ) : view !== "chat" ? (
                            <Library api={session.api} space={space} />
                        ) : (
                            <Chat api={session.api} space={space} />
                        )
                    ) : (
                        <div className="empty">
                            <h1>No tienes espacios asignados</h1>
                            <p>
                                Pide a tu administrador que te dé acceso a un
                                espacio.
                            </p>
                        </div>
                    )}
                </main>
                <footer className="footer">
                    Archivo <span>Conocimiento con contexto.</span>
                </footer>
            </div>
        </div>
    );
}
