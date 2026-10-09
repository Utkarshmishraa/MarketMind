import http from 'http';
import { NextResponse } from 'next/server';

const AI_PORT = () => parseInt(process.env.AI_PORT || '8000', 10);
let _lastUniverseByQuery = new Map();

function traceHeaders(request, path) {
  const headers = {};
  const rid = request.headers.get('x-request-id');
  const cid = request.headers.get('x-correlation-id');
  let page = request.headers.get('x-client-page');
  if (!page) {
    try {
      const ref = request.headers.get('referer');
      page = ref ? new URL(ref).pathname : '-';
    } catch {
      page = '-';
    }
  }
  const action = request.headers.get('x-client-action') || `GET /api${path}`;
  if (rid) headers['x-request-id'] = rid;
  if (cid) headers['x-correlation-id'] = cid;
  if (page) headers['x-client-page'] = page;
  if (action) headers['x-client-action'] = action;
  return headers;
}

function aiGet(path, timeoutMs = 45000, headers = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      { hostname: '127.0.0.1', port: AI_PORT(), path, method: 'GET', headers },
      (res) => {
        const parts = [];
        res.on('data', (chunk) => parts.push(chunk));
        res.on('end', () => {
          const raw = Buffer.concat(parts).toString('utf-8');
          if (!raw) {
            resolve({ status: res.statusCode || 502, body: {} });
            return;
          }
          try {
            resolve({ status: res.statusCode || 502, body: JSON.parse(raw) });
          } catch {
            reject(new Error('backend non-json response'));
          }
        });
      }
    );
    req.setTimeout(timeoutMs, () => {
      req.destroy();
      reject(new Error('backend timeout'));
    });
    req.on('error', reject);
    req.end();
  });
}

function aiPost(path, timeoutMs = 45000, headers = {}) {
  const requestHeaders = { ...headers };
  if (process.env.MARKETMIND_API_TOKEN) requestHeaders['x-marketmind-api-token'] = process.env.MARKETMIND_API_TOKEN;
  return new Promise((resolve, reject) => {
    const req = http.request(
      { hostname: '127.0.0.1', port: AI_PORT(), path, method: 'POST', headers: requestHeaders },
      (res) => {
        const parts = [];
        res.on('data', (chunk) => parts.push(chunk));
        res.on('end', () => {
          const raw = Buffer.concat(parts).toString('utf-8');
          if (!raw) {
            resolve({ status: res.statusCode || 502, body: {} });
            return;
          }
          try {
            resolve({ status: res.statusCode || 502, body: JSON.parse(raw) });
          } catch {
            reject(new Error('backend non-json response'));
          }
        });
      }
    );
    req.setTimeout(timeoutMs, () => {
      req.destroy();
      reject(new Error('backend timeout'));
    });
    req.on('error', reject);
    req.end();
  });
}

export async function GET(request) {
  const query = new URL(request.url).search || '';
  const key = query;
  try {
    const path = `/tickers/universe${query}`;
    const { status, body } = await aiGet(path, 45000, traceHeaders(request, path));
    if (status >= 200 && status < 300 && body && typeof body === 'object') {
      _lastUniverseByQuery.set(key, { body, savedAt: Date.now() });
    }
    return NextResponse.json(body, { status });
  } catch {
    const cached = _lastUniverseByQuery.get(key);
    if (cached?.body) {
      return NextResponse.json({ ...cached.body, stale: true }, { status: 200 });
    }
    return NextResponse.json({ items: [], total: 0, offset: 0, limit: 0, offline: true }, { status: 200 });
  }
}

export async function POST(request) {
  try {
    const body = await request.json().catch(() => ({}));
    const forceRefresh = body?.forceRefresh !== false;
    const params = new URLSearchParams();
    params.set('force_refresh', forceRefresh ? 'true' : 'false');
    const path = `/tickers/universe/sync?${params.toString()}`;
    // 2× Kite instrument downloads (30 s each) + 8 k-row DB ops → needs > 90 s
    const { status, body: payload } = await aiPost(path, 180000, traceHeaders(request, path));
    return NextResponse.json(payload, { status });
  } catch (error) {
    return NextResponse.json(
      {
        message: 'Ticker universe sync proxy could not reach the AI service.',
        detail: error instanceof Error ? error.message : 'unknown error',
      },
      { status: 503 }
    );
  }
}
