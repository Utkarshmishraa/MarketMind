import { holdingsController } from '@/lib/server/portfolio/holdings-controller.js';

export function GET(request) {
  return holdingsController.get(request);
}
