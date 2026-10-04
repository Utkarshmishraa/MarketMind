// Minimal server-sent-events reader for POST streams (EventSource cannot POST).

export interface StreamEvent {
  type: string;
  [key: string]: unknown;
}

/** Yield each `data: {json}` event from a streaming fetch response. */
export async function* readEvents(response: Response): AsyncGenerator<StreamEvent> {
  if (!response.body) return;
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary: number;
      while ((boundary = buffer.indexOf("\n\n")) !== -1) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        for (const line of block.split("\n")) {
          if (!line.startsWith("data: ")) continue;
          try {
            yield JSON.parse(line.slice(6)) as StreamEvent;
          } catch {
            /* ignore a malformed event rather than breaking the stream */
          }
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}

/** Turn a non-OK response into a readable message. */
export async function errorMessage(response: Response): Promise<string> {
  const body = await response.json().catch(() => ({}) as Record<string, unknown>);
  const detail = (body as Record<string, unknown>).error ?? (body as Record<string, unknown>).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return "The request was not valid.";
  return `HTTP ${response.status}`;
}
