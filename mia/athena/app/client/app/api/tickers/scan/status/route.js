import { tickerScanController } from '@/lib/server/tickers/scan-controller.js';

export async function GET(request) {
  return tickerScanController.getStatus(request);
}
