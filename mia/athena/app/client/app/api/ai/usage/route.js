import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

const CACHE_TTL_MS = 30_000;
const UPSTREAM_TIMEOUT_MS = 12000;
let cachedPayload = null;
let cachedAt = 0;
let inFlight = null;

function fallbackPayload() {
  return {
    updatedAt: null,
    totals: {
      requests: 0,
      errors: 0,
      promptTokens: 0,
      completionTokens: 0,
      totalTokens: 0,
      durationMs: 0,
      loadMs: 0,
      maxTokensRequested: 0,
    },
    byTask: [],
    recent: [],
    modelInventory: [],
    configured: {},
    deterministicTokenUsage: {},
  };
}

function getFreshCache() {
  if (!cachedPayload) return null;
  if (Date.now() - cachedAt > CACHE_TTL_MS) return null;
  return cachedPayload;
}

function traceHeaders(request) {
  const h = new Headers();
  const rid = request.headers.get('x-request-id');
  const cid = request.headers.get('x-correlation-id');
  const page = request.headers.get('x-client-page');
  const action = request.headers.get('x-client-action');
  if (rid) h.set('x-request-id', rid);
  if (cid) h.set('x-correlation-id', cid);
  if (page) h.set('x-client-page', page);
  if (action) h.set('x-client-action', action);
  return h;
}

export async function GET(request) {
  const cached = getFreshCache();
  if (cached) return NextResponse.json(cached, { status: 200 });

  if (inFlight) {
    const data = await inFlight.catch(() => null);
    return NextResponse.json(data || cachedPayload || fallbackPayload(), { status: 200 });
  }

  const headers = traceHeaders(request);
  inFlight = fetch(`${AI()}/ai/usage`, {
    cache: 'no-store',
    signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    headers,
  })
    .then(async (res) => {
      if (!res.ok) return null;
      return res.json();
    })
    .catch(() => null)
    .finally(() => { inFlight = null; });

  try {
    const data = await inFlight;
    if (data) { cachedPayload = data; cachedAt = Date.now(); }
    return NextResponse.json(data || cachedPayload || fallbackPayload(), { status: 200 });
  } catch {
    return NextResponse.json(cachedPayload || fallbackPayload(), { status: 200 });
  }
}
