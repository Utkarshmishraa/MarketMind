import { writeProxyController } from '@/lib/server/service-write/write-proxy-controller.js';

// T-1190: browser writes to decisions, trades and server, forwarded with the service token attached server-side.
export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

export async function POST(request, context) { return writeProxyController.forward(request, context); }
export async function PUT(request, context) { return writeProxyController.forward(request, context); }
export async function PATCH(request, context) { return writeProxyController.forward(request, context); }
export async function DELETE(request, context) { return writeProxyController.forward(request, context); }
