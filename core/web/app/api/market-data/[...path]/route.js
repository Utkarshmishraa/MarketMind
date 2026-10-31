import { marketInsightRelayController } from '@/lib/server/market-insight/relay-controller.js';

export async function GET(request, context) {
  return marketInsightRelayController.get(request, context);
}
