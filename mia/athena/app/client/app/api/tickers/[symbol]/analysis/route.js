import http from 'http';
import { NextResponse } from 'next/server';

const AI_PORT = () => parseInt(process.env.AI_PORT || '8000', 10);

function aiGet(path, timeoutMs = 45000) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      { hostname: '127.0.0.1', port: AI_PORT(), path, method: 'GET' },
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
                message: 'Ticker analysis proxy received a non-JSON backend response.',
                detail: raw.slice(0, 240),
              },
            });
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

export async function GET(request, { params }) {
  try {
    const symbol = encodeURIComponent(String(params?.symbol || '').trim());
    const query = new URL(request.url).search || '';
    const { status, body } = await aiGet(`/tickers/${symbol}/analysis${query}`);
    return NextResponse.json(body, { status });
  } catch (error) {
    return NextResponse.json(
      {
        message: 'Ticker analysis proxy could not reach the AI service.',
        detail: error instanceof Error ? error.message : 'unknown error',
      },
      { status: 503 }
    );
  }
}
