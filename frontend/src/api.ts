export class ApiError extends Error {
    constructor(public status: number) {
        super(
            (
                {
                    401: "La sesión ha caducado. Vuelve a acceder.",
                    403: "No tienes permiso para esta operación.",
                    404: "El documento ya no está disponible.",
                    409: "La información ha cambiado. Actualiza y vuelve a intentarlo.",
                    413: "El archivo supera los 10 MiB permitidos.",
                    415: "Selecciona un documento PDF o DOCX.",
                    422: "Revisa los datos de la solicitud.",
                    429: "Se ha alcanzado el límite de uso. Inténtalo más tarde.",
                    503: "El servicio no está disponible todavía. Inténtalo de nuevo en unos instantes.",
                } as Record<number, string>
            )[status] ?? "No se ha podido completar la solicitud.",
        );
    }
}
export const errorMessage = (error: unknown) =>
    error instanceof ApiError
        ? error.message
        : "No se ha podido conectar. Comprueba la conexión e inténtalo de nuevo.";

export class ApiClient {
    private pending = new Set<AbortController>();
    private closed = false;
    constructor(
        private token: string,
        private onExpired: () => void,
    ) {}
    expire() {
        this.onExpired();
    }
    close() {
        this.closed = true;
        this.token = "";
        this.pending.forEach((c) => c.abort());
        this.pending.clear();
    }
    async request<T>(path: string, init: RequestInit = {}): Promise<T> {
        if (this.closed) throw new DOMException("Session closed", "AbortError");
        const controller = new AbortController();
        this.pending.add(controller);
        const timeout = setTimeout(() => controller.abort(), 20000);
        try {
            const response = await this.fetch(path, {
                ...init,
                signal: init.signal
                    ? AbortSignal.any([init.signal, controller.signal])
                    : controller.signal,
            });
            return (await response.json()) as T;
        } finally {
            clearTimeout(timeout);
            this.pending.delete(controller);
        }
    }
    async fetch(path: string, init: RequestInit): Promise<Response> {
        if (this.closed || !path.startsWith("/v1/"))
            throw new DOMException("Invalid session request", "AbortError");
        const headers = new Headers(init.headers);
        headers.set("Authorization", `Bearer ${this.token}`);
        const response = await fetch(path, {
            ...init,
            headers,
            cache: "no-store",
            credentials: "omit",
            redirect: "error",
            referrerPolicy: "no-referrer",
        });
        if (!response.ok) {
            if (response.status === 401) this.onExpired();
            throw new ApiError(response.status);
        }
        return response;
    }
}
