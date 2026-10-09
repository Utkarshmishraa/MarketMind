import { NextResponse } from 'next/server';
import { withLocalApiToken } from '@/lib/server-api-token.js';

const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

function buildBackendUrl(request, params) {
  const pathParts = Array.isArray(params?.path) ? params.path : [];
  const encodedPath = pathParts.map((part) => encodeURIComponent(String(part))).join('/');
  const query = new URL(request.url).search || '';
  return `${AI()}/research/${encodedPath}${query}`;
}

async function proxyRequest(request, params, method) {
  const target = buildBackendUrl(request, params);
  const init = {
    method,
    headers: {},
    cache: 'no-store',
    signal: AbortSignal.timeout(15000),
  };
  if (method !== 'GET') {
    const payload = await request.json().catch(() => ({}));
    init.headers['content-type'] = 'application/json';
    init.body = JSON.stringify(payload);
  }
  const upstream = await fetch(target, method === 'GET' ? init : withLocalApiToken(init));
  const text = await upstream.text();
  let body;
  try {
    body = text ? JSON.parse(text) : {};
  } catch {
    body = { message: 'Research proxy received non-JSON backend response.', detail: text.slice(0, 240) };
  }
  return NextResponse.json(body, { status: upstream.status });
}

export async function GET(request, { params }) {
  try {
    return await proxyRequest(request, params, 'GET');
  } catch (error) {
    return NextResponse.json(
      {
        message: 'Research proxy could not reach the AI service.',
        detail: error instanceof Error ? error.message : 'unknown error',
      },
      { status: 503 }
    );
  }
}

export async function POST(request, { params }) {
  try {
    return await proxyRequest(request, params, 'POST');
  } catch (error) {
    return NextResponse.json(
      {
        message: 'Research proxy could not reach the AI service.',
        detail: error instanceof Error ? error.message : 'unknown error',
      },
      { status: 503 }
    );
  }
}
