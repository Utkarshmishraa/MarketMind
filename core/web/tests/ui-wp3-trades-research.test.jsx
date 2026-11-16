// UI refinement spec of 16 Nov 2026 (local-data/reviews/2026-11-17-ui-refinement-spec.md), work package 3: Trades and
// Research. Each case fails on the old code: the raw GTT code on the Open position (TO1), three won / lost counts for one
// day's trades (TO2/TH1), numbers that ran together in Research › Idea types (RR1), register ids as names (RR2), an empty
// "Winning now" ranked act-now (RR4) and one "Not tested" row per untested type (RR7). Fixed SIMULATED data; no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {gttChip, planChips} from '../components/trades/OpenFacts.jsx';
import {WONLOST_LABEL, extraKpis, oneCountTotals} from '../components/trades/trades-extras.js';
import {totalsKpis} from '../lib/trade-totals.js';
import {FamiliesTable, recordText, untestedLine} from '../components/backtesting/FamiliesTab.jsx';
import {DrawerProvider} from '../components/ui/Drawer.tsx';
import {familyName} from '../components/backtesting/model.js';
import {winningNow} from '../components/backtesting/winning-now.js';
import {screenTokens} from '../lib/ui-core/plain-words.js';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();

describe('TO1: the broker GTT state in words', () => {
  it('NO_MATCHING_ACTIVE_EXIT, UNAVAILABLE and a set GTT read as words; no served code on the chip', () => {
    expect(gttChip({status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []})).toMatchObject({text: 'No Kite GTT exit', help: 'No Kite GTT exit found for this position.'});
    expect(gttChip({status: 'UNAVAILABLE', triggers: []})).toMatchObject({text: 'GTT not read', tone: 'act'});
    expect(gttChip({status: 'AVAILABLE', triggers: [{trigger: 92, label: 'STOP_TRIGGER'}]})).toMatchObject({text: 'Kite GTT set', help: 'Kite GTT exit set · triggers 92.00'});
    expect(gttChip(null).text).toBe('No GTT');
    const chips = planChips({file: {gtt: {status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []}}});
    for (const c of chips) expect(screenTokens(`${c.text} ${c.help || ''}`)).toEqual([]);
  });
});

// The 16 Nov live shape: 21 trades on Monday, the day counted 5 / 16 (gross realised) and the week 6 / 15 (net)
const TOTALS = {state: 'ok', today: {label: 'Today', is_today: true, net: -9000, trades: 21, won: 5, lost: 16, open: 0},
  week: {from: '2026-11-16', to: '2026-11-16', net: -9100, trades: 21, won: 6, lost: 15, unknown: 0}};

describe('TO2 / TH1: one won / lost count on the page, its window in the label', () => {
  it('every tile that counts won / lost says the same numbers, the week tally (net after charges)', () => {
    const tiles = [...totalsKpis(oneCountTotals(TOTALS)), ...extraKpis({totals: TOTALS})];
    const said = tiles.map(t => [t.label, t.value, t.change || ''].join(' ')).join(' | ');
    expect(said).not.toMatch(/5 won|16 lost|5 \/ 16/);
    const wl = tiles.find(t => t.id === 'wonlost');
    expect(wl).toMatchObject({label: WONLOST_LABEL, value: '6 / 15'});
    expect(wl.label).toMatch(/this week/);
    expect(tiles.find(t => t.id === 'week').change).toBe('21 trades · 6 won · 15 lost');
    expect(tiles.find(t => t.id === 'today').change).toBe('21 trades');   // the net stays, the other basis' counts go
  });
  it('under Both each account block drops its day counts alike', () => {
    const both = oneCountTotals({state: 'ok', accounts: [{account: {letter: 'A', label: 'A'}, ...TOTALS}, {account: {letter: 'B', label: 'B'}, ...TOTALS}]});
    expect(both.accounts.map(a => [a.today.won, a.today.lost, a.week.won])).toEqual([[undefined, undefined, 6], [undefined, undefined, 6]]);
    expect(oneCountTotals(null)).toBeNull();
  });
});

const ROW = (over = {}) => ({key: 'TRIAL_NIFTY_ORB60-CE', name: `${familyName('TRIAL_NIFTY_ORB60')} · CE`, grade: 'NO EDGE', badge: {word: 'No edge yet', tone: 'act'},
  why: '', missing: [], earned: null, estimate: false, trades: '35', win: '40%', result: '−₹12', tone: 'loss', lastRun: 'Mon 16 Nov', raw: {}, ...over});

describe('RR1 / RR2 / RR7: Research › Idea types reads as words and numbers apart', () => {
  it('the trades and the hit rate share one labelled cell; the date is never glued to a dash', () => {
    expect(recordText(ROW())).toBe('35 trades · 40% hit target 1');
    expect(recordText(ROW({trades: '1', win: '—'}))).toBe('1 trade');
    const html = renderToStaticMarkup(<DrawerProvider><FamiliesTable rows={[ROW(), ROW({key: 'X-PE', trades: '2,121', win: '4%'})]} view={null} /></DrawerProvider>);
    const t = text(html);
    expect(t).toContain('35 trades · 40% hit target 1');
    expect(t).toContain('2,121 trades · 4% hit target 1');
    expect(t).not.toMatch(/\d{3,}%|—\s*Mon 16 Nov|3540/);
  });
  it('register ids are names: no "Trial nifty orb60", "S02 trend pullback"', () => {
    expect(familyName('TRIAL_NIFTY_ORB60')).toBe('NIFTY 60-min opening range (trial)');
    expect(familyName('TRIAL_BANKNIFTY_ST30')).toBe('BANKNIFTY Supertrend 30 min (trial)');
    expect(familyName('trial_nifty_gapdown_go')).toBe('NIFTY gap-down continuation (trial)');
    expect(familyName('S02_TREND_PULLBACK')).toBe('Trend pullback');
    expect(familyName('S03_VOL_COMPRESSION')).not.toMatch(/S03|vol compression/i);
  });
  it('the untested types are one line, not one row each', () => {
    const rows = [ROW(), {key: 'A-untested', kind: 'UNTESTED', name: 'Stock breakout', trades: '—', win: '—', result: '—', badge: {word: 'Not tested', tone: 'mute'}, missing: []},
      {key: 'B-untested', kind: 'UNTESTED', name: 'Stock pullback', trades: '—', win: '—', result: '—', badge: {word: 'Not tested', tone: 'mute'}, missing: []}];
    expect(untestedLine(rows)).toBe('2 types not tested yet: Stock breakout, Stock pullback');
    const html = renderToStaticMarkup(<DrawerProvider><FamiliesTable rows={rows} view={null} /></DrawerProvider>);
    expect((html.match(/data-testid="family-row"/g) || []).length).toBe(1);
    expect(text(html)).not.toContain('Not tested');
  });
});

describe('RR4: an empty Winning now ranks info, never act-now', () => {
  it('nothing winning is info; something winning is watch', () => {
    expect(winningNow({rows: []})).toMatchObject({winning: 0, chip: 'None winning now', urgency: 'info'});
    const edge = {key: 'E', name: 'Edge · CE', grade: 'PROVEN', badge: {word: 'Proven'}, result: '+₹50', trades: '90', raw: {recent: {last_60: {expectancy_rs: 20}}}};
    expect(winningNow({rows: [edge]})).toMatchObject({winning: 1, urgency: 'watch'});
  });
});
