import http from 'http';
import { NextResponse } from 'next/server';

const AI_PORT = () => parseInt(process.env.AI_PORT || '8000', 10);
let _lastGoodStatus = null;
let _lastGoodAt = 0;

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

function aiGet(path, timeoutMs = 10000, headers = {}) {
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

export async function GET(request) {
  try {
    const path = '/tickers/scan/status';
    const { status, body } = await aiGet(path, 10000, traceHeaders(request, path));
    if (status >= 200 && status < 300 && body && typeof body === 'object') {
      _lastGoodStatus = body;
      _lastGoodAt = Date.now();
    }
    return NextResponse.json(body, { status });
  } catch (error) {
    if (_lastGoodStatus && typeof _lastGoodStatus === 'object') {
      return NextResponse.json(
        {
          ..._lastGoodStatus,
          stale: true,
          staleAgeMs: Math.max(0, Date.now() - _lastGoodAt),
          lastError:
            _lastGoodStatus.lastError ||
            (error instanceof Error ? error.message : 'backend-unreachable'),
        },
        { status: 200 }
      );
    }
    return NextResponse.json(
      {
        running: false,
        lastRunAt: null,
        lastDurationMs: 0,
        lastError: error instanceof Error ? error.message : 'backend-offline',
        activeTickers: 0,
        totalAlerts: 0,
        lastRun: null,
        intervalSeconds: 60,
        offline: true,
      },
      { status: 200 }
    );
  }
}
