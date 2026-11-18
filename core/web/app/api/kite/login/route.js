import { brokerController } from '@/lib/server/broker/broker-controller';

export async function GET(request) { return brokerController.kiteLogin(request); }
