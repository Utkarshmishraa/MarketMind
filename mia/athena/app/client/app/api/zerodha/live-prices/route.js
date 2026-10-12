import { livePricesController } from '@/lib/server/live-prices/live-prices-controller.js';

export function GET(request) {
  return livePricesController.get(request);
}
