import { NextResponse } from 'next/server';

const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

function isoDate(daysAgo = 0) {
  const date = new Date(Date.now() - daysAgo * 24 * 60 * 60 * 1000);
  return date.toISOString().slice(0, 10);
}

export async function POST(request) {
  try {
    const body = await request.json().catch(() => ({}));
    const payload = {
      symbol: String(body?.symbol || '').trim().toUpperCase(),
      start_date: String(body?.start_date || body?.startDate || isoDate(365)).slice(0, 10),
      end_date: String(body?.end_date || body?.endDate || isoDate(0)).slice(0, 10),
      config: {
        ...(body?.config && typeof body.config === 'object' ? body.config : {}),
        strategy: body?.strategy || body?.config?.strategy || 'default',
      },
    };
    const response = await fetch(`${AI()}/wealth/backtest/run`, withLocalApiToken({
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(payload),
      cache: 'no-store',
      signal: AbortSignal.timeout(45000),
    }));
    const data = await response.json().catch(() => ({}));
    return NextResponse.json(data, { status: response.status });
  } catch (error) {
    return NextResponse.json(
      {
        message: 'Backtest run proxy could not reach the AI service.',
        detail: error instanceof Error ? error.message : 'unknown error',
      },
      { status: 503 }
    );
  }
}
import { withLocalApiToken } from '@/lib/server-api-token.js';
