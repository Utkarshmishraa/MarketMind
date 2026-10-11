import { brokerController } from '@/lib/server/broker/broker-controller.js';

export async function GET(request) { return brokerController.getKiteDiagnostics(request); }
