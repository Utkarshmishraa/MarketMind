import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;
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
