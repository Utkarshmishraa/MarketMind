// T-467 (T-403 MF6) / T-1826: the Development page's copied handoff says where to work as CLAUDE.md does (own worktree,
// lead merges into develop) and words the freeze window from the settings registry rows ops.freeze_start /
// ops.freeze_end (deploy/ops.conf), never a typed time (old: HANDOFF_FREEZE = '08:15-15:45', C:\DONOTDELETE path).
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const { HANDOFF_WHERE, handoffFreeze } = await import('../components/DevelopmentBoard.jsx');

describe('Development handoff text', () => {
  it('names the worktree rule, not an old path or branch', () => {
    expect(HANDOFF_WHERE).toMatch(/own git worktree/);
    expect(HANDOFF_WHERE).toMatch(/develop/);
    expect(HANDOFF_WHERE).not.toMatch(/DONOTDELETE|product-review-2026-10/);
  });
  it('words the freeze from the registry anchor rows', () => {
    const rows = [{id: 'ops.freeze_start', value: 'CM_CAS.open-60m'}, {id: 'ops.freeze_end', value: 'FO.close+5m'}];
    expect(handoffFreeze(rows)).toBe('No deploys from 60 min before the cash open to 5 min after the F&O close on trading days.');
    expect(handoffFreeze([{id: 'ops.freeze_start', value: '08:15'}, {id: 'ops.freeze_end', value: '15:45'}]))
      .toBe('No deploys from 08:15 IST to 15:45 IST on trading days.');
  });
  it('a missing window holds the whole trading day and never calls the registry unreadable (T-1819)', () => {
    for (const rows of [undefined, [{id: 'ops.freeze_start', value: 'XX.open'}, {id: 'ops.freeze_end', value: '15:45'}]]) {
      expect(handoffFreeze(rows)).toMatch(/whole trading day counts as frozen/);
      expect(handoffFreeze(rows)).not.toMatch(/unreadable/);
    }
  });
  it('the component source has no typed freeze time, stale path, branch or window', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'components', 'DevelopmentBoard.jsx'), 'utf8');
    expect(src).not.toMatch(/\d{2}:\d{2}\s*-\s*\d{2}:\d{2}/);
    expect(src).not.toMatch(/D:\\+Projects|DONOTDELETE|branch develop|product-review-2026-10/);
  });
});
