import { brokerController } from '@/lib/server/broker/broker-controller.js';

export const POST = (request) => brokerController.saveKiteCredentials(request);
