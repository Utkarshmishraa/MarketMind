import { brokerController } from '@/lib/server/broker/broker-controller.js';

export async function PUT(request, context) { return brokerController.activateAccount(request, context); }
export async function PATCH(request, context) { return brokerController.updateAccount(request, context); }
export async function DELETE(request, context) { return brokerController.removeAccount(request, context); }
