import { ApiError } from "./api";
import type { Answer } from "./types";
import { validAnswer } from "./answerContract";
export class StreamError extends Error {
    constructor() {
        super("La respuesta se interrumpió. Vuelve a intentarlo.");
    }
}
// A bounded line decoder handles UTF-8 split across transport chunks and all SSE newlines.
export async function readAnswer(
    response: Response,
    onProgress: () => void,
): Promise<Answer> {
    if (
        !response.headers
            .get("content-type")
            ?.startsWith("text/event-stream") ||
        !response.body
    )
        throw new StreamError();
    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8", { fatal: true });
    let line = "",
        name = "",
        data: string[] = [],
        skipLF = false,
        total = 0,
        pending: Answer | null = null,
        finished: Answer | null = null;
    let requestId: string | null = null;
    function consumeLine() {
        if (!line) {
            if (data.length) {
                let value: unknown;
                try {
                    value = JSON.parse(data.join("\n"));
                } catch {
                    throw new StreamError();
                }
                if (
                    !value ||
                    typeof value !== "object" ||
                    !("request_id" in value) ||
                    typeof value.request_id !== "string"
                )
                    throw new StreamError();
                if (requestId && requestId !== value.request_id)
                    throw new StreamError();
                requestId = value.request_id;
                if (name === "progress") {
                    if (pending) throw new StreamError();
                    onProgress();
                } else if (name === "answer") {
                    if (pending || !validAnswer(value)) throw new StreamError();
                    pending = value as Answer;
                } else if (name === "done") {
                    if (!pending) throw new StreamError();
                    finished = pending;
                } else if (name === "error") {
                    throw new ApiError(
                        "status_code" in value &&
                            typeof value.status_code === "number"
                            ? value.status_code
                            : 503,
                    );
                } else throw new StreamError();
            }
            name = "";
            data = [];
        } else if (!line.startsWith(":")) {
            const colon = line.indexOf(":");
            const field = colon === -1 ? line : line.slice(0, colon);
            let value = colon === -1 ? "" : line.slice(colon + 1);
            if (value.startsWith(" ")) value = value.slice(1);
            if (field === "event") name = value;
            else if (field === "data") data.push(value);
        }
        line = "";
    }
    try {
        while (!finished) {
            const chunk = await reader.read();
            if (chunk.done) throw new StreamError();
            total += chunk.value.byteLength;
            if (total > 524288) throw new StreamError();
            for (const char of decoder.decode(chunk.value, { stream: true })) {
                if (skipLF && char === "\n") {
                    skipLF = false;
                    continue;
                }
                skipLF = false;
                if (char === "\r" || char === "\n") {
                    consumeLine();
                    skipLF = char === "\r";
                } else {
                    line += char;
                    if (line.length > 262144) throw new StreamError();
                }
                if (finished) break;
            }
        }
        return finished;
    } finally {
        try {
            await reader.cancel();
        } catch {
            // An aborted fetch can reject cancellation; retain the original error.
        } finally {
            reader.releaseLock();
        }
    }
}
