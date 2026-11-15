// @vitest-environment node
// Owner mandate Part 9 (4 Nov 2026), behaviour tests on SIMULATED fixtures with a fixed clock (no pixels):
//  3. TEST data opens a run at its first row and an empty instant says why, and the live ideas never mix into the TEST
//  lanes; 4. an alert opens Charts on its contract, timeframe, day and time (centred, marked), one link everywhere;
//  5./6. one left-menu component and one width token (the Ideas list = the Charts rail). Each "old code" note says how the
//  test fails on the code before Part 9. (1./2., the old Ideas list's controls, went with the old Desk: T-3266.)
import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';
import {alertBarTime, alertChartHref, alertWindow, linkTimeframe, parseAlertChartLink} from '../lib/alert-chart-link.js';
import {alertMarker, replayNote} from '../components/chart/display.js';
import {SideHead, SideNav, sideActive} from '../components/ui/SideNav.tsx';

const require = createRequire(import.meta.url);
const R = require('../lib/desk-logic/desk-review.js');
const HERE = path.dirname(fileURLToPath(import.meta.url));
const read = rel => readFileSync(path.join(HERE, '..', rel), 'utf8');
const NOW = Date.parse('2026-11-04T06:00:00Z');   // 11:30 IST

describe('Part 9 · one left menu, one width', () => {
  it('the width is one token per window size, used by the page template and the Charts rail, never a page copy', () => {
    const tokens = read('app/ui-tokens.css');
    for (const w of ['1366', '1600', '1920']) expect(tokens).toContain(`--side-w: ${LAYOUT.bp[w].side}px;`);
    expect(tokens).toContain(`--side-col: min(var(--side-w), ${LAYOUT.sideMaxPct}%);`);
    expect(tokens).not.toMatch(/--list-w|--picker-w/);   // old code: a 400-480 px list and a 260-300 px picker
    expect(read('lib/ui-core/ui.css')).toMatch(/\.ui-content\[data-list\] \{ grid-template-columns: var\(--side-col\) minmax\(0, 1fr\); \}/);
    expect(read('lib/ui-core/ui.css')).not.toMatch(/data-ui-page="Desk"/);   // old code: a Desk-only column rule
    expect(read('components/chart/LiveChart.module.css')).toMatch(/\.grid \{ display: grid; grid-template-columns: var\(--side-col\)/);
  });

  it('SideNav: the controls first, a section head with its title and count, folded with the summary, the active row marked', () => {
    const html = renderToStaticMarkup(<SideNav label="Trades list" testid="x" controls={<button type="button">Review</button>}>
      <SideHead open onToggle={() => {}} title="Open" count={2} />
      <SideHead open={false} onToggle={() => {}} title="Closed today" count={3} newest={NOW} />
      <button type="button" className="ui-side-item" {...sideActive(true)}>row</button>
    </SideNav>);
    expect(html).toMatch(/^<nav class="ui-side" aria-label="Trades list" data-testid="x"><div class="ui-side-controls" role="group"/);
    expect(html).toMatch(/aria-expanded="true"[^>]*><span class="ui-fold-mark"[^>]*><\/span><span class="ui-side-title" title="Open">Open<\/span><span class="ui-side-count" data-field="count">2<\/span>/);
    expect(html).toMatch(/aria-expanded="false"[\s\S]*Closed today<\/span><span class="ui-fold-sum"[^>]*>3/);   // folded: the summary says the count once
    expect(html).toContain('aria-current="true" data-active="true"');
    expect(sideActive(false, 'selected')).toEqual({'aria-selected': false, 'data-active': undefined});
  });
});

describe('Part 9 · an alert opens its chart (one link)', () => {
  it('keeps symbol, contract, strike, type, expiry, timeframe, day and time; the reader gives them back', () => {
    const href = alertChartHref({symbol: 'NIFTY', contract: 'NIFTY26N1025200CE', strike: 25200, optionType: 'ce', expiry: '2026-11-10',
      timeframe: '15m', at: '2026-11-04T10:20:00+05:30', what: 'activated', entry: 120, stop: 100, t1: 150});
    const link = parseAlertChartLink(new URL(href, 'http://x').search);
    expect(link).toMatchObject({symbol: 'NIFTY', kind: 'index', contract: 'NIFTY26N1025200CE', exchange: 'NFO', strike: 25200, optionType: 'CE',
      expiry: '2026-11-10', timeframe: '15minute', date: '2026-11-04', at: Date.parse('2026-11-04T04:50:00Z') / 1000, what: 'activated',
      chartSymbol: 'NIFTY26N1025200CE', entry: 120, stop: 100, t1: 150});
    expect(new URL(alertChartHref({symbol: 'SENSEX', contract: 'SENSEX26N0682000PE', at: '2026-11-04T10:20:00+05:30'}), 'http://x').searchParams.get('exchange')).toBe('BFO');
    expect(alertChartHref({symbol: 'RELIANCE', at: 'not a time'})).toBeNull();
    expect([linkTimeframe('5'), linkTimeframe('1h'), linkTimeframe('weird')]).toEqual(['5minute', '60minute', null]);
    expect(replayNote(link)).toMatch(/^HISTORICAL REPLAY · NIFTY26N1025200CE \(strike 25200 CE, expiry 2026-11-10\) on NIFTY activated at .* IST/);
  });

  it('the chart centres the alert time and marks the candle that holds it', () => {
    const at = Date.parse('2026-11-04T04:52:00Z') / 1000;
    const bars = [0, 1, 2, 3].map(i => ({time: Date.parse('2026-11-04T04:45:00Z') / 1000 + i * 300}));
    expect(alertWindow(at, '5minute')).toEqual({from: at - 30 * 300, to: at + 30 * 300});   // old code: 2 h before, 3 h after
    expect(alertBarTime(bars, at)).toBe(bars[1].time);
    expect(alertMarker({at, what: 'activated'}, bars)).toMatchObject({time: bars[1].time, shape: 'arrowDown', text: 'ACTIVATED 10:22'});
    expect(alertMarker({at: bars[0].time - 60, what: 'x'}, bars)).toBeNull();
  });

});
