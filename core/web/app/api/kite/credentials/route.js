import { brokerController } from '@/lib/server/broker/broker-controller';

export async function POST(request) { return brokerController.saveKiteCredentials(request); }
