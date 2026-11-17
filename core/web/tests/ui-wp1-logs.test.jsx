// @vitest-environment node
// UI refinement L1-L6 (review of 16 Nov 2026, System › Logs): raw key=value warnings ("Slow page or read
// symbol=read:/api/ideas/config-context error=... repeats=counted_until_recovered"), "Http request: GET /health/live
// answered 503", "Show: Everything" with 7,305 alternating market-data info lines, the whole day in raw monospace, the
// line list a one-column card, a lone last KPI tile on a phone. Fails on the old code: no plainLogText, the default level
// was Everything, interleaved heartbeats were never folded, the whole day had no plain view.
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import {DEFAULT_LEVEL, LEVEL_CHOICES, foldRepeats, plainLogText, rowText, splitFields} from '../components/logs/logs-model.js';
import {notCollectedHelp} from '../components/logs/LogsPage.jsx';
import {screenGuardHits} from '../lib/plain-words.js';

describe('L1 / L2 / L4: one plain sentence per logged line', () => {
  it('a slow-read warning reads as a sentence; the raw fields are not on its face', () => {
    const raw = 'Slow page or read symbol=read:/api/ideas/config-context error=Config context read takes 805 ms (budget 500 ms) count=14 window_s=900 repeats=counted_until_recovered';
    expect(splitFields(raw).fields.symbol).toBe('read:/api/ideas/config-context');
    const s = plainLogText(raw, 'ideas');
    expect(s).toBe('Ideas: settings read slow, 805 ms against 500 ms, 14 times in 15 min');
    expect(screenGuardHits(s)).toEqual([]);
  });

  it('a failed health check names the service', () => {
    expect(plainLogText('Http request: GET /health/live answered 503', 'trades')).toBe('Trades service did not answer its health check (503)');
    expect(rowText({service: 'trades', level: 'ERROR', message: 'Http request: GET /health/live answered 503'})).toBe('Trades service did not answer its health check (503)');
  });

  it('a whole-day line in words: states, counts and waits', () => {
    const s = plainLogText('News: run DEGRADED, 67 new of 1183 stories, 33/34 feeds answered, next run in 900 s', 'ai');
    expect(s).toBe('News: run partly working, 67 new of 1183 stories, 33 of 34 feeds answered, next run in 15 min');
  });
});

describe('L3: warnings and errors first; heartbeats folded per minute', () => {
  it('the page opens on warnings and alerts (T-3807: the three owner levels)', () => {
    expect(DEFAULT_LEVEL).toBe('WARN');
    expect(LEVEL_CHOICES[0].id).toBe('WARN');
  });

  it('two info lines alternating within a minute fold into one counted row each', () => {
    const at = s => `2026-11-16T10:15:${String(s).padStart(2, '0')}+05:30`;
    const rows = [];
    for (let i = 0; i < 20; i += 1) {
      rows.push({id: `a${i}`, service: 'market-data', level: 'INFO', message: 'Market data upstream', at: at(59 - i * 2)});
      rows.push({id: `b${i}`, service: 'market-data', level: 'INFO', message: 'Kite market request', at: at(58 - i * 2)});
    }
    const groups = foldRepeats(rows);
    expect(groups).toHaveLength(2);
    expect(groups.map(g => g.count)).toEqual([20, 20]);
  });

  it('a warning never folds into another minute or into an info line', () => {
    const rows = [{id: 1, service: 'ideas', level: 'WARNING', message: 'x', at: '2026-11-16T10:15:00+05:30'},
      {id: 2, service: 'ideas', level: 'INFO', message: 'y', at: '2026-11-16T10:15:00+05:30'},
      {id: 3, service: 'ideas', level: 'WARNING', message: 'x', at: '2026-11-16T10:14:00+05:30'}];
    expect(foldRepeats(rows).map(g => g.count)).toEqual([1, 1, 1]);
  });
});

describe('L5 / L6: layout rules', () => {
  it('what is not collected is the page help, not a card; the line list is wide and scrolls inside', () => {
    expect(notCollectedHelp([{service: 'web', why: 'its own browser console'}])).toBe('Not collected here: Web app (its own browser console).');
    const src = readFileSync(new URL('../components/logs/LogsPage.jsx', import.meta.url), 'utf8');
    expect(src).not.toMatch(/id: 'not-here'/);
    expect(src).toMatch(/id: 'lines'[^\n]*w: 2, scroll: true/);
  });

  it('on a phone the KPI tiles wrap into even rows (T-4030: the one row rule, t3949-kpi-rows; L6 odd-last rule retired)', () => {
    const css = readFileSync(new URL('../lib/ui-core/ui.css', import.meta.url), 'utf8');
    expect(css).not.toMatch(/\.ui-kpi:last-child:nth-child\(odd\)/);
    expect(css).toMatch(/--kpi-rows: round\(up, calc\(var\(--kpi-shown\) \/ var\(--kpi-fit\)\), 1\)/);
  });
});
