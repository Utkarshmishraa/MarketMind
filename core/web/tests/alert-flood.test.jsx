// Owner 10 Nov 2026 ("make sure the window is not flooded with alerts"). Fixed samples in the shape of the 9 Nov session's
// peak minute (12:15 IST: 33 new ideas and 34 ready ideas in one minute, several contracts four times over). Chrome pops at
// most LAYOUT.alerts.notifyMax notices per read (critical always), repeats of one contract are one notice, information
// never pops; the Alert box folds repeats into one row with a count and shows at most LAYOUT.alerts.boxVisible rows at
// once. Fails on the old code: chromePlan showed every ringing alert (34 notices) and the box listed every row.
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {collapseRepeats, membersOf, visibleRows} from '../components/alerts-global/alert-box.js';

const NOW = Date.parse('2026-11-09T06:45:30Z');   // 12:15:30 IST
const CONTRACTS = ['DRREDDY26NOV1370PE', 'PREMIERENE26NOV900CE', 'DATAPATTNS26NOV4000CE', 'FEDERALBNK26NOV340CE', 'NATIONALUM26NOV330CE',
  'MANAPPURAM26NOV320PE', 'KEI26NOV4100CE', 'MARUTI26NOV12800PE', 'BDL26NOV1100CE', 'ENRIN26NOV2900CE'];
// 10 contracts, each ready three times (the same idea re-fired) = 30 ringing ready ideas in one read
const ready = CONTRACTS.flatMap((c, i) => [0, 1, 2].map(k => ({id: `r${i}-${k}`, event: 'READY_VERIFIED', severity: 'good', everyEvent: true, verified: true,
  symbol: c.replace(/26NOV.*/, ''), tradingsymbol: c, isNew: true, visual: 'flash', sound: 'chime', why: [], at: NOW - 10000, firedAt: NOW - 10000})));
const stop = {id: 'stop1', event: 'STOP_HIT', severity: 'critical', symbol: 'NIFTY', tradingsymbol: 'NIFTY26NOV25000PE', isNew: true, visual: 'flash',
  sound: 'siren', why: [], at: NOW - 5000};
const info = {id: 'exit1', event: 'TIME_EXIT', severity: 'info', symbol: 'KEI', isNew: true, visual: 'static', sound: 'chime', why: [], at: NOW - 5000};

describe('Chrome notifications never flood', () => {
  let CN, shown;
  beforeEach(async () => {
    vi.resetModules();
    shown = [];
    const m = new Map();
    vi.stubGlobal('window', {localStorage: {getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k)},
      matchMedia: () => ({matches: false}), focus() {}, dispatchEvent() {}, location: {pathname: '/home', assign() {}}});
    vi.stubGlobal('Notification', class { static get permission() { return 'granted'; } constructor(t) { this.title = t; this.close = () => {}; shown.push(this); } });
    vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200})));
    CN = await import('../components/alerts-global/chrome-notify.js');
    window.localStorage.setItem(CN.PREF_KEY, 'on');
  });
  afterEach(() => vi.unstubAllGlobals());

  it('pops at most a few notices for the peak minute, critical first, the rest in one summary', () => {
    const {show} = CN.chromePlan([...ready, stop, info], NOW, 600000);
    expect(show.length).toBeLessThanOrEqual(LAYOUT.alerts.notifyMax);
    expect(show[0].id).toBe('stop1');
    const summary = show.find(e => e.flow === 'summary');
    expect(summary).toBeTruthy();
    // every ringing ready idea is covered once: by its own notice, a folded repeat, or the summary
    const covered = show.filter(e => e.severity !== 'critical').flatMap(CN.memberIds);
    expect(new Set(covered)).toEqual(new Set(ready.map(e => e.id)));
    expect(CN.notificationText(summary).title).toMatch(/^\+\d+ more alerts$/);
  });
  it('folds repeats of one contract into one notice and never pops information', () => {
    const {show} = CN.chromePlan([...ready.slice(0, 3), info, {...info, id: 'exit2', sound: 'siren'}], NOW, 600000);
    expect(show.map(e => e.id)).toEqual(['r0-0']);
    expect(CN.memberIds(show[0])).toEqual(['r0-0', 'r0-1', 'r0-2']);
  });
  it('a later read pops nothing again for what was already shown or summarised', () => {
    CN.offerToChrome([...ready, stop], {plays: true, readOnly: false, now: NOW, market: 'open'});
    const first = shown.length;
    expect(first).toBeGreaterThan(0);   // the market state is given: not held back
    expect(first).toBeLessThanOrEqual(LAYOUT.alerts.notifyMax);
    CN.offerToChrome([...ready, stop], {plays: true, readOnly: false, now: NOW + 5000, market: 'open'});
    expect(shown.length).toBe(first);
  });
});

describe('the Alert box shows a few rows, repeats folded', () => {
  const rows = [
    {id: 'c1', tier: 'crit', word: 'YOUR STOP', contract: 'NIFTY26NOV25000PE', source: 'alert'},
    ...ready.map(e => ({id: e.id, tier: 'dec', word: 'READY, VERIFIED', contract: e.tradingsymbol, source: 'alert'})),
    {id: 'data:feed', tier: 'act', word: 'DATA', contract: 'Alerts', source: 'data'},
  ];
  it('one row per contract and tier with its count; every alert stays reachable', () => {
    const folded = collapseRepeats(rows);
    expect(folded).toHaveLength(1 + CONTRACTS.length + 1);
    expect(folded[1]).toMatchObject({id: 'r0-0', count: 3});
    expect(membersOf(folded).map(i => i.id).sort()).toEqual(rows.map(i => i.id).sort());
  });
  it('at most boxVisible rows at once, the rest behind Show more', () => {
    const folded = collapseRepeats(rows);
    const v = visibleRows(folded, LAYOUT.alerts.boxVisible);
    expect(v.shown).toHaveLength(LAYOUT.alerts.boxVisible);
    expect(v.hidden).toBe(folded.length - LAYOUT.alerts.boxVisible);
    expect(visibleRows(folded, LAYOUT.alerts.boxVisible, true).shown).toHaveLength(folded.length);
  });
  it('every critical row is shown even past the cap', () => {
    const crit = Array.from({length: 7}, (_, i) => ({id: `k${i}`, tier: 'crit', word: 'YOUR STOP', contract: `C${i}`}));
    expect(visibleRows(crit, LAYOUT.alerts.boxVisible).shown).toHaveLength(7);
  });
});
