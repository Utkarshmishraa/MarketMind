import { NextResponse } from 'next/server';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { CONFIG_FILES, buildContextConfig } from '@/components/market-insight/lib/context-config';
import { configDir } from '@/components/market-insight/lib/context-dir';

// T-392: read-only configuration for the Market insight v2 layout: the ONE shared stale limit
// (market_context.yaml, the Orchestrator context card's limit), the option floors, the exchange holidays and the
// current session era's times. Reads four non-secret files in mia/config; writes nothing, relays nothing, takes no
// input. A static segment, so Next serves it ahead of the [...path] Insight relay (whose allow-list is unchanged).

async function read(dir, name) {
  try {
    return await readFile(path.join(dir, name), 'utf8');
  } catch {
    return null;
  }
}

export async function GET() {
  const dir = configDir();
  const entries = await Promise.all(Object.entries(CONFIG_FILES).map(async ([key, name]) => [key, await read(dir, name)]));
  const files = Object.fromEntries(entries);
  const body = buildContextConfig(files);
  for (const [key, name] of Object.entries(CONFIG_FILES)) if (files[key] === null) body.problems.push(`${name} not found`);
  return NextResponse.json(body, { status: 200, headers: { 'Cache-Control': 'no-store' } });
}
