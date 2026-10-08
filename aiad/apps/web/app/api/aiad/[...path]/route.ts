import { readFile } from "node:fs/promises";
import path from "node:path";

/**
 * Server-side proxy to the AIAD backend.
 *
 * The browser never sees the session token: it is read from a file here, on the server, and
 * attached to the upstream request. Only an allowlist of endpoints is forwarded (read-only GETs
 * plus the streaming POSTs and the explicit apply), cross-site and non-loopback requests are refused, request bodies
 * are size-capped, and a client abort (the Stop button) is propagated to the backend.
 */
export const dynamic = "force-dynamic";

const GET_ALLOWED = new Set([
  "status", "evidence", "trust", "route", "hardware", "models", "health", "projects", "runs",
  "market/status", "market/decisions", "market/analytics", "market/desk", "market/test-mode", "reference/status",
  "data/knowledge/search", "data/knowledge/documents", "data/knowledge/metrics", "data/requests",
  "data/storage", "admission", "clients",
]);
// One request's detail: data/requests/<numeric id> (the only GET with a non-alphabetic segment).
const REQUEST_DETAIL = (segments: string[]) =>
  segments.length === 3 && segments[0] === "data" && segments[1] === "requests" && /^\d{1,12}$/.test(segments[2]);
const POST_ALLOWED = new Set(["chat", "propose", "apply", "market/explain", "market/ask", "reference/daily", "settings/retention"]);
const SEGMENT = /^[a-z][a-z-]*$/;
const UPSTREAM = process.env.AIAD_API_URL ?? "http://127.0.0.1:8766";
const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "[::1]"]);
const MAX_BODY_BYTES = 64 * 1024;

function tokenFile(): string {
  if (process.env.AIAD_TOKEN_FILE) return process.env.AIAD_TOKEN_FILE;
  const base = process.env.LOCALAPPDATA ?? process.env.XDG_DATA_HOME ?? "";
  return path.join(base, "AIAD", "session_token");
}

function json(body: unknown, status: number): Response {
  return Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
}

async function readToken(): Promise<string | null> {
  try {
    return (await readFile(tokenFile(), "utf-8")).trim();
  } catch {
    return null;
  }
}

function hostOk(request: Request): boolean {
  const host = (request.headers.get("host") ?? "").replace(/:\d+$/, "");
  return LOOPBACK_HOSTS.has(host) && request.headers.get("sec-fetch-site") !== "cross-site";
}

/**
 * Read a request body, giving up as soon as it exceeds `max` bytes. The declared Content-Length is
 * checked first, and the stream is cancelled mid-read, so an oversized body is never fully buffered.
 */
async function readLimited(request: Request, max: number): Promise<string | null> {
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (Number.isFinite(declared) && declared > max) return null;
  const reader = request.body?.getReader();
  if (!reader) return "";
  const chunks: Uint8Array[] = [];
  let total = 0;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > max) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
  const all = new Uint8Array(total);
  let offset = 0;
  for (const c of chunks) {
    all.set(c, offset);
    offset += c.byteLength;
  }
  return new TextDecoder().decode(all);
}

export async function GET(
  request: Request,
  ctx: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  if (!hostOk(request)) return json({ error: "request refused" }, 403);
  const { path: segments } = await ctx.params;
  if (!REQUEST_DETAIL(segments) && (segments.length > 3 || !segments.every((p) => SEGMENT.test(p)) || !GET_ALLOWED.has(segments.join("/")))) {
    return json({ error: "not found" }, 404);
  }

  const token = await readToken();
  if (!token) {
    return json({ error: "backend session token not found; start the backend with `ai-router serve`" }, 503);
  }
  const url = new URL(request.url);
  try {
    const upstream = await fetch(`${UPSTREAM}/v1/${segments.join("/")}${url.search}`, {
      headers: { "X-AIAD-Token": token },
      cache: "no-store",
      signal: AbortSignal.timeout(20000),
    });
    return new Response(await upstream.text(), {
      status: upstream.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch {
    return json({ error: "AIAD backend is not reachable on " + UPSTREAM }, 502);
  }
}

export async function POST(
  request: Request,
  ctx: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  if (!hostOk(request)) return json({ error: "request refused" }, 403);
  // A state-changing request must come from this very origin, never from another site.
  const origin = request.headers.get("origin");
  const host = request.headers.get("host");
  if (!origin || !host || origin !== `http://${host}`) return json({ error: "request refused" }, 403);
  if (!(request.headers.get("content-type") ?? "").startsWith("application/json")) {
    return json({ error: "expected application/json" }, 415);
  }

  const { path: segments } = await ctx.params;
  if (segments.length > 2 || !segments.every((p) => SEGMENT.test(p)) || !POST_ALLOWED.has(segments.join("/"))) {
    return json({ error: "not found" }, 404);
  }

  const body = await readLimited(request, MAX_BODY_BYTES);
  if (body === null) return json({ error: "request too large" }, 413);

  const token = await readToken();
  if (!token) {
    return json({ error: "backend session token not found; start the backend with `ai-router serve`" }, 503);
  }
  try {
    const upstream = await fetch(`${UPSTREAM}/v1/${segments.join("/")}`, {
      method: "POST",
      headers: { "X-AIAD-Token": token, "Content-Type": "application/json" },
      body,
      cache: "no-store",
      signal: request.signal, // the browser's Stop aborts the upstream request too
    });
    return new Response(upstream.body, {
      status: upstream.status,
      headers: {
        "Content-Type": upstream.headers.get("content-type") ?? "application/json",
        "Cache-Control": "no-store",
        "X-Accel-Buffering": "no",
      },
    });
  } catch {
    return json({ error: "AIAD backend is not reachable on " + UPSTREAM }, 502);
  }
}
