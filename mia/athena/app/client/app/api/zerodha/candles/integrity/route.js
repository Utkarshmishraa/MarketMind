import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');

// T-425 (dummy-data audit item 18): Athena offline is UNAVAILABLE with the reason and null counts, never zero counts.
function unavailable(reason) {
  return NextResponse.json({ status: 'UNAVAILABLE', reason, offline: true, totalSymbolsOnDisk: null, sampleSize: null,
    averageQuality: null, lowQualityCount: null, staleCount: null, symbols: [] }, { status: 200 });
}

export async function GET(request) {
  const { searchParams } = new URL(request.url);
  const sample = searchParams.get('sample') || '20';

  try {
    const res = await fetch(`${AI()}/zerodha/candles/integrity?sample=${sample}`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(30000),
    });
    if (!res.ok) return unavailable(`HTTP ${res.status} from the MarketMind server`);
    return NextResponse.json(await res.json(), { status: 200 });
  } catch {
    return unavailable('MarketMind server unreachable');
  }
}
