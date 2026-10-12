import { tickerAnalysisController } from '@/lib/server/tickers/analysis-controller.js';

export async function GET(request, context) {
  return tickerAnalysisController.get(request, context);
}
