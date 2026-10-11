import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';

const AI = () => serverBackend('athena');

export async function GET(request) {
  try {
    const query = new URL(request.url).search || '';
    const response = await fetch(`${AI()}/wealth/backtest/runs${query}`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(15000),
    });
    const data = await response.json().catch(() => ({}));
    const items = Array.isArray(data?.items)
      ? data.items
      : Array.isArray(data?.runs)
      ? data.runs
      : [];
    return NextResponse.json(
      {
        ...(data && typeof data === 'object' ? data : {}),
        items,
        count: Number.isFinite(Number(data?.count)) ? Number(data.count) : items.length,
      },
      { status: response.status }
    );
  } catch (error) {
    return NextResponse.json(
      {
        items: [],
        count: 0,
        offline: true,
        message: 'Backtest runs proxy could not reach the AI service.',
        detail: error instanceof Error ? error.message : 'unknown error',
      },
      { status: 200 }
    );
  }
}