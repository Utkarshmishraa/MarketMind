import { livePricesController } from '@/lib/server/live-prices/live-prices-controller.js';

export const GET = (request) => livePricesController.get(request);
