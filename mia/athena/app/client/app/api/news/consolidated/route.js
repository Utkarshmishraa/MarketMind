import { consolidatedNewsController } from '@/lib/server/news/consolidated-controller.js';

export async function GET(request) {
  return consolidatedNewsController.get(request);
}
