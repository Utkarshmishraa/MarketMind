import { brokerController } from '@/lib/server/broker/broker-controller.js';

export const GET = (request) => brokerController.listAccounts(request);
export const POST = (request) => brokerController.createAccount(request);
