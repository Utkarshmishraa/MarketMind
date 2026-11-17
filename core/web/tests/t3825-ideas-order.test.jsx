// T-3825 part 4 (owner 17 Nov 2026: "verify if latest card is being displayed on top of ideas page in all buttons"): the
// ideas service orders every band newest state change first (core/ideas/desk_view.rank, tested in
// core/ideas/tests/test_t3825_needs_you.py with the eight rows read live at 10:34). The page keeps that served order
// under every filter, says on each card the time it sorts by, and counts "new" by the state change, never the signal
// candle. Fixed SIMULATED rows, a fixed clock; no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import DeskRows, {DeskRow} from '../components/desk/DeskRows';
import {actParts, deskSections, newSince, onlyMine, statusText} from '../components/desk/desk-view-model';
import {kindSections} from '../components/desk/kinds';
import {alertBox} from '../components/alerts-global/alert-box.js';
import {bannerLine, bannerView} from '../components/alerts-global/surfaces.js';
import {actNowCounts, actNowWords, servedNeedsYou} from '../lib/alert-view.js';

const NOW = Date.parse('2026-11-17T10:34:00+05:30');
const t = hhmm => `2026-11-17T${hhmm}:00+05:30`;
const row = (key, part, kind, under, side, status, candle, changed, extra = {}) => ({key, band: 'act', part, group: 'stock_option',
  kind: 'idea', label: `Buy ${under} (SIMULATED)`, status, idea_kind: kind, underlying: under, side, numbers: [], at: t(candle),
  changed_at: t(changed), changed: `${part === 'take' ? 'since' : 'at'} ${changed}`, ...extra});
// served order (core/ideas/desk_view.rank): Take now, then Sent, still running (owner 16 Nov, T-3687: kept until its
// exit); newest change first inside each part
const BODY = {rows: [
  row('idea:niftydec', 'take', 'index_options', 'NIFTY', 'call', 'Ready', '10:00', '10:32'),
  row('idea:midcp', 'take', 'index_options', 'MIDCPNIFTY', 'call', 'Ready again', '10:15', '10:21', {my_strategy: true}),
  row('idea:bse', 'take', 'stock_options', 'BSE', 'call', 'Ready', '10:15', '10:17', {my_strategy: true}),
  row('idea:prestige', 'running', 'stock_options', 'PRESTIGE', 'call', 'Confirming again', '10:15', '10:30', {my_strategy: true}),
  row('idea:cdsl', 'running', 'stock_options', 'CDSL', 'call', 'No longer takeable', '10:15', '10:28'),
  row('idea:sensex', 'running', 'index_options', 'SENSEX', 'call', 'No longer takeable', '09:20', '10:17'),
]};
const first = sections => Object.fromEntries(sections.map(s => [s.id, s.rows[0]?.key || null]));

describe('one Act now list: the banner, the bell and Ideas read the served list (T-3825)', () => {
  const served = {needs_you: {count: 2, items: [
    {key: 'idea:e-bse', kind: 'idea', idea_id: 'I-BSE', event_id: 'e-bse', label: 'Buy BSE NOV 4000 CE', at: t('10:33')},
    {key: 'idea:e-cdsl', kind: 'idea', idea_id: 'I-CDSL', event_id: 'e-cdsl', label: 'Buy CDSL NOV 1460 CE', at: t('10:20')}]}};
  it('an idea of the served Act now list is listed and counted once; the bell says what it counts', () => {
    const box = alertBox({monitor: {alerts: [], queue: {items: []}, active: [], ...served}, now: NOW});
    expect(box.items.filter(i => i.actNow).map(i => i.ideaId).sort()).toEqual(['I-BSE', 'I-CDSL']);
    expect(box.actNow).toEqual({count: 2, ideas: 2, trades: 0, critical: 0});
    expect(actNowWords(box.actNow)).toBe('2 need you now: 2 to take now; ones you marked Seen are not counted');
    expect(servedNeedsYou({})).toBeNull();   // no served list: the act-now rule decides alone (older service)
  });
  it('an alert row counts once per idea, a trade alert apart; lapsed, seen-group and system rows never', () => {
    const rows = [{id: 'a', ideaId: 'I-1', actNow: true, kind: 'idea'}, {id: 'b', ideaId: 'I-1', actNow: true, kind: 'idea'},
      {id: 'c', actNow: true, kind: 'trade', tier: 'crit'}, {id: 'd', ideaId: 'I-2', actNow: true, kind: 'idea', lapsed: true},
      {id: 'e', actNow: true, kind: 'system'}, {id: 'f', ideaId: 'I-3', actNow: false, kind: 'idea'}];
    expect(actNowCounts(rows)).toEqual({count: 2, ideas: 1, trades: 1, critical: 1});
  });
  it('the banner names the contract the way the cards do, in plain words, and "+N more" is the rest of that list', () => {
    const target = {id: 't1', tier: 'act', word: 'TARGET', event: 'TARGET_HIT', kind: 'trade', actNow: true, contract: 'NIFTY26N1725000CE',
      plan: {entry: 345.2, stop: 358.3, t1: 421.05}, at: NOW - 1000, trade: '/trades?trade=P1'};
    expect(bannerLine(target)).toBe('NIFTY 17th w NOV 25000 CE reached its target: Entry 345.20 · Stop 358.30 · T1 421.05');
    const older = [1, 2, 3].map(n => ({id: `i${n}`, ideaId: `I-${n}`, tier: 'dec', event: 'READY_VERIFIED', kind: 'idea', actNow: true,
      contract: 'BSE NOV 4000 CE', at: NOW - 10 * 60_000, desk: true}));
    // old code: "+0 more" (only alerts of the last two minutes) beside a bell of 4
    expect(bannerView([target, ...older], NOW)).toMatchObject({id: 't1', more: 3});
  });
});

describe('Ideas: the newest change is first under every button', () => {
  it('every filter keeps the served order, so each part opens with its newest card', () => {
    const parts = sections => Object.fromEntries(actParts(sections.find(s => s.id === 'act')).map(p => [p.id, p.rows[0]?.key || null]));
    const all = deskSections(BODY);
    expect(parts(all)).toEqual({take: 'idea:niftydec', running: 'idea:prestige'});
    expect(parts(kindSections(all, 'index_options'))).toEqual({take: 'idea:niftydec', running: 'idea:sensex'});
    expect(parts(kindSections(all, 'stock_options'))).toEqual({take: 'idea:bse', running: 'idea:prestige'});
    expect(parts(kindSections(all, 'stock_options', 'call', 'BSE'))).toEqual({take: 'idea:bse', running: null});
    expect(parts(onlyMine(all))).toEqual({take: 'idea:midcp', running: 'idea:prestige'});
    expect(first(all)).toEqual({act: 'idea:niftydec', watch: null, info: null});
  });
  it('Act now reads "Act now N · running M" with two labelled parts; "new" counts only what can be taken now', () => {
    const html = render(<DeskRows sections={deskSections(BODY)} now={NOW} selected={null} onSelect={() => {}} since={Date.parse(t('10:20'))} />);
    expect(html).toContain('Take now (3)');
    expect(html).toContain('Sent, still running (3)');
    expect(html).toContain('· running 3');
    expect(html).toMatch(/data-testid="band-new-since"[^>]*>2 new</);   // NIFTY DEC and MIDCPNIFTY; not CDSL (running)
  });
  it('each card says the time it sorts by', () => {
    expect(statusText(BODY.rows[0])).toBe('Ready since 10:32');
    expect(statusText(BODY.rows[4])).toBe('No longer takeable at 10:28');
    expect(statusText({status: 'Watch'})).toBe('Watch');
    const html = render(<DeskRow row={BODY.rows[1]} now={NOW} selected={false} onSelect={() => {}} />);
    expect(html).toContain('Ready again since 10:21');
  });
  it('"new" counts what changed state since the last look, not the signal candle', () => {
    // the NIFTY DEC card's candle is 10:00 but it became Ready at 10:32: new for a look at 10:25 (old code: not new)
    expect(newSince(deskSections(BODY)[0].rows, Date.parse(t('10:25')))).toBe('3 new');
  });
});
