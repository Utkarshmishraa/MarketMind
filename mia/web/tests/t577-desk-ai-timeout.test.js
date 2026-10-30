import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
import { test } from 'vitest';   // vitest collects this folder (node:test found no suite here)

const here = dirname(fileURLToPath(import.meta.url));
const client = readFileSync(resolve(here, '../lib/desk-logic/desk-ai.js'), 'utf8');
const server = readFileSync(resolve(here, '../../orchestrator/aiad_text.py'), 'utf8');

test('T-577: browser waits longer than the server AIAD request budget', () => {
  const clientMs = Number(client.match(/const TIMEOUT_MS = (\d+);/)?.[1]);
  // T-2451: the Desk answer's budget and the transport margin are named constants (one timeout chain in aiad_text.py);
  // the server's whole AIAD call runs under within(call(), budget + NETWORK_MARGIN_S), its total deadline
  const serverWaitSeconds = Number(server.match(/^ANSWER_BUDGET_S = (\d+)/m)?.[1]);
  const transportGraceSeconds = Number(server.match(/^NETWORK_MARGIN_S = (\d+)/m)?.[1]);
  assert.ok(/within\(call\(\), budget \+ NETWORK_MARGIN_S\)/.test(server), 'the AIAD call keeps its total deadline');

  assert.ok(clientMs > (serverWaitSeconds + transportGraceSeconds) * 1000,
    `client timeout ${clientMs}ms must exceed server budget ${(serverWaitSeconds + transportGraceSeconds) * 1000}ms`);
});
