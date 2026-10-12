import { stockDeepDiveController } from '@/lib/server/stocks/deep-dive-controller.js';

export async function GET(request, context) {
  return stockDeepDiveController.get(request, context);
}
