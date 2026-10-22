import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
import { test } from 'vitest';   // vitest collects this folder (node:test found no suite here)

const here = dirname(fileURLToPath(import.meta.url));
const client = readFileSync(resolve(here, '../../orchestrator/dashboard/desk-ai.js'), 'utf8');
const server = readFileSync(resolve(here, '../../orchestrator/aiad_text.py'), 'utf8');

test('T-577: browser waits longer than the server AIAD request budget', () => {
  const clientMs = Number(client.match(/const TIMEOUT_MS = (\d+);/)?.[1]);
  const serverWaitSeconds = Number(server.match(/wait=(\d+)\)\s*\n\s*return \{"answer"/)?.[1]);
  // T-1381: the server's whole AIAD call runs under within(call(), wait + N), its total deadline
  const transportGraceSeconds = Number(server.match(/within\(call\(\), wait \+ (\d+)\)/)?.[1]);

  assert.ok(clientMs > (serverWaitSeconds + transportGraceSeconds) * 1000,
    `client timeout ${clientMs}ms must exceed server budget ${(serverWaitSeconds + transportGraceSeconds) * 1000}ms`);
});
