import { financeAccountsController } from '@/lib/server/finance/accounts-controller.js';

export const GET = () => financeAccountsController.get();
export const POST = request => financeAccountsController.post(request);
