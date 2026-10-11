import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');
const FALLBACK = { accounts: [], totalBalance: 0, forecastWindowDays: 30, forecastedBalance: 0, projectedSavings: 0, explanationCard: null, offline: true };
export async function GET() {
  try {
    const res = await fetch(`${AI()}/finance/forecast`, { cache: 'no-store', signal: AbortSignal.timeout(10000) });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json(FALLBACK, { status: 200 });
  }
}
