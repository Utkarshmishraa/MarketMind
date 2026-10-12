import { financeSalaryCreditController } from '@/lib/server/finance/salary-credit-controller.js';

export async function POST(request) {
  return financeSalaryCreditController.post(request);
}
