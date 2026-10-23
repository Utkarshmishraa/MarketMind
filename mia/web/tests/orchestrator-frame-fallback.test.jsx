// T-469 (T-389 should-fix): the embedded Orchestrator is never a blank frame; a failed probe names when it went away.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { ORCH_HEALTH_PATH, probeOrchestrator, unreachableText } from '../lib/orchestrator-frame.js';

describe('Orchestrator frame fallback', () => {
  it('names the first failure time in IST and says positions are UNKNOWN', () => {
    expect(unreachableText(new Date('2026-10-09T04:02:00Z'))).toBe('Orchestrator unreachable since 09:32 IST · positions UNKNOWN');
  });

  it('probe: 2xx is up; an HTTP error, a network error or a timeout is down (never throws)', async () => {
    const seen = [];
    expect(await probeOrchestrator(async (u) => { seen.push(u); return { status: 'ok' }; })).toBe(true);
    expect(await probeOrchestrator(async () => { throw new Error('HTTP 502'); })).toBe(false);   // the one getJson's error
    expect(await probeOrchestrator(async () => { throw new Error('unreachable'); })).toBe(false);
    expect(seen).toEqual([ORCH_HEALTH_PATH]);
  });

  it('the page swaps the frame for the notice; the standalone link is retired (T-1401)', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'app', 'orchestrator', 'page.jsx'), 'utf8');
    const guide = fs.readFileSync(path.join(__dirname, '..', 'components', 'CardGuide.jsx'), 'utf8');
    expect(src).toMatch(/downSince \? \(/);
    expect(src).toMatch(/role="alert"/);
    expect(src).toMatch(/className="insight-embed-page orchestrator-full-bleed"/);
    expect(src).toMatch(/<PageHeader title="Desk" \/>/);
    expect(guide).not.toMatch(/Open Orchestrator standalone/);   // T-1401 (owner 23 Oct): no stand-alone Desk opening
    expect(src).toMatch(/useLiveQuery\(\{key: \['orchestrator-probe'\], queryFn: \(\) => probeOrchestrator\(\), intervalMs: PROBE_MS\}/);
    expect(src).toMatch(/run.count >= 2 \? run.first : null/);   // one slow probe never swaps the live frame
  });
});
