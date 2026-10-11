import { brokerController } from '@/lib/server/broker/broker-controller.js';

export const GET = (request) => brokerController.getKiteStatus(request);
