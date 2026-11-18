import { marketInsightRelayController } from '@/lib/server/market-insight/relay-controller';

export async function GET(request, context) {
  return marketInsightRelayController.get(request, context);
}
