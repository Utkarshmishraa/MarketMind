import { tickerScanController } from '@/lib/server/tickers/scan-controller.js';

export async function POST(request) {
  return tickerScanController.run(request);
}
