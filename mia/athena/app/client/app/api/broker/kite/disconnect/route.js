import { brokerController } from '@/lib/server/broker/broker-controller.js';

export async function POST(request) { return brokerController.disconnectKite(request); }
