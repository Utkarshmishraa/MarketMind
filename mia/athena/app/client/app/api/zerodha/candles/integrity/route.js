import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

export async function GET(request) {
  const { searchParams } = new URL(request.url);
  const sample = searchParams.get('sample') || '20';

  try {
    const res = await fetch(`${AI()}/zerodha/candles/integrity?sample=${sample}`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(30000),
    });
    if (!res.ok) {
      return NextResponse.json(
        { totalSymbolsOnDisk: 0, sampleSize: 0, averageQuality: 0, lowQualityCount: 0, staleCount: 0, symbols: [], offline: true },
        { status: 200 },
      );
    }
    return NextResponse.json(await res.json(), { status: 200 });
  } catch {
    return NextResponse.json(
      { totalSymbolsOnDisk: 0, sampleSize: 0, averageQuality: 0, lowQualityCount: 0, staleCount: 0, symbols: [], offline: true },
      { status: 200 },
    );
  }
}
