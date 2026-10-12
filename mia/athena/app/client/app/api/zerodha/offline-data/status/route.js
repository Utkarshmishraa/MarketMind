import { offlineDataController } from '@/lib/server/portfolio/offline-data-controller.js';

export function GET(request) {
  return offlineDataController.get(request);
}
