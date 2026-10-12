import { tickerUniverseController } from '@/lib/server/tickers/universe-controller.js';

export async function GET(request) {
  return tickerUniverseController.getUniverse(request);
}

export async function POST(request) {
  return tickerUniverseController.syncUniverse(request);
}
