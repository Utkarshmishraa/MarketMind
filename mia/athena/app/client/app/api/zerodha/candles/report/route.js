import { candleReportController } from '@/lib/server/portfolio/candle-report-controller.js';

export function GET(request) {
  return candleReportController.get(request);
}
