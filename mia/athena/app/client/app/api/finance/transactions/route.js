import { financeTransactionsController } from '@/lib/server/finance/transactions-controller.js';

export const GET = request => financeTransactionsController.get(request);
export const POST = request => financeTransactionsController.post(request);
