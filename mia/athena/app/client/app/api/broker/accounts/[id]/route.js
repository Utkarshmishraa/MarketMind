import { brokerController } from '@/lib/server/broker/broker-controller.js';

export const PUT = (request, context) => brokerController.activateAccount(request, context);
export const PATCH = (request, context) => brokerController.updateAccount(request, context);
export const DELETE = (request, context) => brokerController.removeAccount(request, context);
