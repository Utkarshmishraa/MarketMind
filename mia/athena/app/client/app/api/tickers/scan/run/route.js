import http from 'http';
import { NextResponse } from 'next/server';

const AI_PORT = () => parseInt(process.env.AI_PORT || '8000', 10);

function aiPost(path, timeoutMs = 6000) {
  const headers = process.env.MARKETMIND_API_TOKEN
    ? { 'x-marketmind-api-token': process.env.MARKETMIND_API_TOKEN }
    : {};
  return new Promise((resolve, reject) => {
    const req = http.request(
      { hostname: '127.0.0.1', port: AI_PORT(), path, method: 'POST', headers },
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
            resolve({
              status: res.statusCode || 502,
              body: {
                message: 'Ticker scan proxy received a non-JSON backend response.',
                raw,
              },
            });
          }
        });
        res.on('error', reject);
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

export async function POST(request) {
  try {
    const { forceUniverseRefresh = false, maxSymbols = 0 } = await request.json().catch(() => ({}));
    const params = new URLSearchParams();
    if (forceUniverseRefresh) params.set('force_universe_refresh', 'true');
    if (Number(maxSymbols) > 0) params.set('max_symbols', String(Number(maxSymbols)));
    const query = params.toString();
    const { status, body } = await aiPost(`/tickers/scan/run${query ? `?${query}` : ''}`);
    return NextResponse.json(body, { status });
  } catch (error) {
    const detail = error instanceof Error ? error.message : 'unknown error';
    if (detail === 'backend timeout') {
      return NextResponse.json(
        {
          accepted: false,
          running: true,
          message: 'Scan trigger timed out waiting for backend confirmation. Scanner may still be starting; watch scan status.',
          symbolsScanned: 0,
          alertsCreated: 0,
          durationMs: 0,
          source: 'manual_trigger_timeout',
          detail,
        },
        { status: 202 }
      );
    }
    return NextResponse.json(
      {
        message: 'Ticker scan proxy could not reach the AI service.',
        detail,
      },
      { status: 503 }
    );
  }
}
