import { writeProxyController } from '@/lib/server/service-write/write-proxy-controller.js';

// T-1190: browser writes to decisions, trades and server, forwarded with the service token attached server-side.
export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

export async function POST(request) { return writeProxyController.forward(request); }
export async function PUT(request) { return writeProxyController.forward(request); }
export async function PATCH(request) { return writeProxyController.forward(request); }
export async function DELETE(request) { return writeProxyController.forward(request); }
