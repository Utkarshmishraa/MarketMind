import { marketInsightContextController } from '@/lib/server/market-insight/context-controller.js';

export async function GET() {
  return marketInsightContextController.get();
}
