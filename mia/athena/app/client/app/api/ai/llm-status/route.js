import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

const CACHE_TTL_MS = 30_000;
const UPSTREAM_TIMEOUT_MS = 12000;
let cachedPayload = null;
let cachedAt = 0;
let inFlight = null;

function fallbackPayload() {
  return {
    available: false,
    defaultModel: 'Offline',
    models: [],
    installedModels: [],
    hint: 'AI service offline',
    lastInference: {},
  };
}

function normalizePayload(payload) {
  const data = payload && typeof payload === 'object' ? payload : {};
  const models = Array.isArray(data.models)
    ? data.models
    : (Array.isArray(data.installedModels) ? data.installedModels : []);
  const recommendations = data.recommendations && typeof data.recommendations === 'object'
    ? data.recommendations
    : {};
  return {
    ...data,
    models,
    installedModels: Array.isArray(data.installedModels) ? data.installedModels : models,
    defaultModel: data.defaultModel || recommendations.default || models[0] || '',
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

  // Deduplicate concurrent requests: if an upstream fetch is already in-flight,
  // wait for it rather than firing a second parallel upstream call.
  if (inFlight) {
    const data = await inFlight.catch(() => null);
    return NextResponse.json(data || cachedPayload || fallbackPayload(), { status: 200 });
  }

  const started = Date.now();
  const headers = traceHeaders(request);
  inFlight = fetch(`${AI()}/ai/llm-status`, {
    cache: 'no-store',
    signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    headers,
  })
    .then(async (res) => {
      console.info('[athena-proxy] GET /api/ai/llm-status ->', res.status, `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
      if (!res.ok) return null;
      return normalizePayload(await res.json());
    })
    .catch(() => {
      console.warn('[athena-proxy] GET /api/ai/llm-status -> fallback', `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
      return null;
    })
    .finally(() => { inFlight = null; });

  try {
    const data = await inFlight;
    if (data) { cachedPayload = data; cachedAt = Date.now(); }
    return NextResponse.json(data || cachedPayload || fallbackPayload(), { status: 200 });
  } catch {
    return NextResponse.json(cachedPayload || fallbackPayload(), { status: 200 });
  }
}
