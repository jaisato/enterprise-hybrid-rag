import { test, expect } from "@playwright/test";
import { readAnswer, StreamError } from "../src/stream";
import { ApiError } from "../src/api";
const id = "11111111-1111-4111-8111-111111111111";
const answer = {
    request_id: id,
    status: "abstained",
    answer: "Sin evidencia: información insuficiente.",
    claims: [],
    reason: "no_evidence",
    model: null,
};
const frame = (event: string, data: object, ending = "\n") =>
    `event: ${event}${ending}data: ${JSON.stringify(data)}${ending}${ending}`;
function response(text: string, split = 1) {
    const bytes = new TextEncoder().encode(text);
    let index = 0;
    return new Response(
        new ReadableStream<Uint8Array>({
            pull(controller) {
                if (index === bytes.length) {
                    controller.close();
                    return;
                }
                controller.enqueue(bytes.slice(index, index + split));
                index = Math.min(bytes.length, index + split);
            },
        }),
        { headers: { "content-type": "text/event-stream" } },
    );
}
for (const ending of ["\n", "\r\n", "\r"])
    test(`handles split UTF-8 and ${JSON.stringify(ending)} frames`, async () => {
        let progress = 0;
        const text =
            ": heartbeat" +
            ending +
            ending +
            frame("progress", { request_id: id }, ending) +
            frame("answer", answer, ending) +
            frame("done", { request_id: id }, ending);
        expect(await readAnswer(response(text), () => progress++)).toEqual(
            answer,
        );
        expect(progress).toBe(1);
    });
test("does not publish a response without terminal confirmation", async () => {
    await expect(
        readAnswer(response(frame("answer", answer)), () => {}),
    ).rejects.toBeInstanceOf(StreamError);
});
test("rejects cross-request terminal events and malformed claims", async () => {
    await expect(
        readAnswer(
            response(
                frame("answer", answer) +
                    frame("done", { request_id: "other" }),
            ),
            () => {},
        ),
    ).rejects.toBeInstanceOf(StreamError);
    await expect(
        readAnswer(
            response(
                frame("answer", {
                    ...answer,
                    status: "answered",
                    claims: [{}],
                }) + frame("done", { request_id: id }),
            ),
            () => {},
        ),
    ).rejects.toBeInstanceOf(StreamError);
});
test("provider detail is not exposed and oversized streams are bounded", async () => {
    await expect(
        readAnswer(
            response(
                frame("error", {
                    request_id: id,
                    status_code: 503,
                    detail: "private",
                }),
            ),
            () => {},
        ),
    ).rejects.toBeInstanceOf(ApiError);
    await expect(
        readAnswer(response("x".repeat(300000), 8192), () => {}),
    ).rejects.toBeInstanceOf(StreamError);
});
