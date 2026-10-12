import { brokerController } from '@/lib/server/broker/broker-controller.js';

export async function GET(request) { return brokerController.listAccounts(request); }
export async function POST(request) { return brokerController.createAccount(request); }
