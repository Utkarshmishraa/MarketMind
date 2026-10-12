import { financeForecastController } from '@/lib/server/finance/forecast-controller.js';

export async function GET() {
  return financeForecastController.get();
}
