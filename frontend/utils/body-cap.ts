// Body-size cap for the BFF routes that stream large bodies (no cookies, no server-only, so node --test can load it).

export type Cap = { maxBytes: number; exceeded?: boolean };

export const tooLarge = (code = "file_too_large") => Response.json({ detail: "request body too large", code }, { status: 413 });

// True when a Content-Length header value is a number over the cap (missing or non-numeric: false, the stream cap covers it).
export const declaredTooLarge = (length: string | null, max: number) => length !== null && /^\d+$/.test(length) && Number(length) > max;

// Passes up to `max` bytes through, then marks `state.exceeded` and errors the stream on the next byte.
export function capStream(max: number, state: { exceeded?: boolean }): TransformStream<Uint8Array, Uint8Array> {
  let seen = 0;
  return new TransformStream({
    transform(chunk, controller) {
      const room = max - seen;
      if (chunk.byteLength > room) {
        if (room > 0) controller.enqueue(chunk.subarray(0, room));
        state.exceeded = true;
        controller.error(new Error("request body too large"));
        return;
      }
      seen += chunk.byteLength;
      controller.enqueue(chunk);
    },
  });
}
