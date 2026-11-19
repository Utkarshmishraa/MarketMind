// T-2320 (owner 29 Oct): OI support and resistance on the price chart, as Option chain switches of the T-2340 toolbar:
// the strike with the most put OI ("support") and call OI ("resistance") with today's change in OI, max pain and PCR,
// labelled "from the option chain, as of HH:MM"; a stale chain draws dashed lines with its age; off-market the last
// session is labelled; every switch has a Learn note; it is context, "not yet tested" (study T-2323). The chain below is a
// SIMULATED /api/oi/analytics answer in market-data's shape (insight_data/domain/chain_view.oi_analytics_from_chain).
// Fails on the old code: the chart had no option-chain levels, no Option chain switches and no OI Learn notes.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {renderWithQuery as render} from './support/render-query';
import {OI_DEFAULT, OI_TOGGLES, oiAsked, oiOverlay, oiSymbol} from '../components/chart/oi-levels.js';
import {NOT_TESTED, OI_LEARN, OI_NO_CHAIN} from '../lib/option-context';   // T-2322: the one shared option-context module
import {chartToggleDefaults, flipToggle, learnNotes, readChartToggles, toolbarButtons, writeChartToggles} from '../components/chart/toolbar-model.js';
import {ChartsView} from '../components/chart/ChartsView.jsx';
import {deriveChart} from '../components/chart/derive.js';
import {resolveView} from '../components/chart/model.js';
import {indexPicks, railSections} from '../components/chart/rail-model.js';
import {resolvePair} from '../components/chart/pairing.js';
import {drawnLines, priceLineOptions} from '../components/chart/display.js';
import {configContext} from './support/config-context.js';

const web = path.join(__dirname, '..');
const read = rel => readFileSync(path.join(web, rel), 'utf8');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const at = (day, hm) => Date.parse(`${day}T${hm}:00+05:30`);
const ALL_ON = {support: true, resist: true, maxPain: true, pcr: true};
// SIMULATED chain answer: put OI largest at 25,000, call OI largest at 25,300 (a WEAK wall), max pain 25,150, PCR 0.874
const CHAIN = {
  symbol: 'NIFTY', spot_price: 25142.5, atm_strike: 25150, pcr: 0.874, pcr_atm_5: 0.91, max_pain: 25150, expiry: '2026-10-13',
  source: 'KITE_LIVE', provider: 'KITE', timestamp: '2026-10-08T11:40:00+05:30', oi_change_status: 'READY',
  walls: {support_strike: 25000, support_oi: 6123450, support_strength: 'CLEAR', resistance_strike: 25300, resistance_oi: 5899000,
    resistance_strength: 'WEAK', definition: 'Strike with the largest put OI ...', caveat: 'There is no evidence ...'},
  strike_comparison: [
    {strike: 25000, ce_oi: 1200000, pe_oi: 6123450, ce_oi_chg: -15000, pe_oi_chg: 412300},
    {strike: 25150, ce_oi: 3100000, pe_oi: 2900000, ce_oi_chg: 80000, pe_oi_chg: 60000},
    {strike: 25300, ce_oi: 5899000, pe_oi: 900000, ce_oi_chg: -230500, pe_oi_chg: 10000},
  ],
};
const NOW = at('2026-10-08', '11:41');

describe('T-2320 the OI overlay from a chain answer', () => {
  it('draws the most-put-OI and most-call-OI strikes with today\'s change, max pain, and says PCR, the source and the time', () => {
    const o = oiOverlay(CHAIN, {on: ALL_ON, symbol: 'NIFTY', nowMs: NOW, staleAfterS: 120});
    expect(o).toMatchObject({state: 'ready', stale: false, closed: false, missing: []});
    expect(o.lines.map(l => [l.id, l.price, l.title, l.lineStyle, l.group])).toEqual([
      ['oi:support', 25000, 'PUT OI 25,000 · +4,12,300 today', 0, 'oi'],
      ['oi:resist', 25300, 'CALL OI 25,300 · −2,30,500 today · weak', 0, 'oi'],
      ['oi:maxPain', 25150, 'MAX PAIN 25,150', 4, 'oi'],
    ]);
    for (const l of o.lines) expect(l.source).toBe('from the option chain, as of 11:40');
    expect(o.facts).toMatchObject({pcr: 0.874, maxPain: 25150, support: {strike: 25000, change: 412300}, resist: {strike: 25300, change: -230500, weak: true}});
    expect(o.note).toBe(`OI levels of NIFTY 50 (expiry 2026-10-13) from the option chain, as of 11:40 · PCR 0.87 · context, not a signal · ${NOT_TESTED}`);
    // one switch draws one line; PCR alone draws none and is said in the note
    expect(oiOverlay(CHAIN, {on: {...OI_DEFAULT, resist: true}, symbol: 'NIFTY', nowMs: NOW}).lines.map(l => l.id)).toEqual(['oi:resist']);
    const pcr = oiOverlay(CHAIN, {on: {...OI_DEFAULT, pcr: true}, symbol: 'NIFTY', nowMs: NOW});
    expect(pcr.lines).toEqual([]);
    expect(pcr.note).toContain('PCR 0.87');
  });

  it('a stale chain (the service says so, or older than the limit in session) draws dashed lines with its age', () => {
    const flagged = oiOverlay({...CHAIN, source: 'KITE_STALE'}, {on: ALL_ON, symbol: 'NIFTY', nowMs: at('2026-10-08', '11:44'), staleAfterS: 120});
    expect(flagged.stale).toBe(true);
    expect(flagged.lines.every(l => l.lineStyle === 2)).toBe(true);
    expect(flagged.lines[0].source).toBe('from the option chain, as of 11:40, STALE 4 min');
    expect(flagged.note).toContain('(dashed lines)');
    const old = oiOverlay(CHAIN, {on: ALL_ON, symbol: 'NIFTY', nowMs: at('2026-10-08', '11:52'), staleAfterS: 120});
    expect(old.stale).toBe(true);
    expect(old.lines.map(l => l.lineStyle)).toEqual([2, 2, 2]);
    expect(old.lines[0].source).toContain('STALE 12 min');
    // inside the limit it is not stale
    expect(oiOverlay(CHAIN, {on: ALL_ON, symbol: 'NIFTY', nowMs: at('2026-10-08', '11:41'), staleAfterS: 120}).stale).toBe(false);
  });

  it('off-market the last session\'s chain is labelled as such (not stale); a fallback without the figures says what is missing', () => {
    const closed = oiOverlay({...CHAIN, source: 'KITE_CLOSED', timestamp: '2026-10-07T15:30:00+05:30'}, {on: ALL_ON, symbol: 'NIFTY', nowMs: at('2026-10-07', '22:00'), staleAfterS: 120});
    expect(closed).toMatchObject({closed: true, stale: false});
    expect(closed.lines[0].source).toBe('from the option chain, last session, as of 15:30 on 7 Oct');
    expect(closed.lines.map(l => l.lineStyle)).toEqual([0, 0, 4]);
    // market-data's out-of-session fallback (insight_data/api.py: KITE_LAST_SESSION) carries no walls, max pain or PCR
    const fallback = oiOverlay({...CHAIN, source: 'KITE_LAST_SESSION', walls: {}, max_pain: null, pcr: null, timestamp: '2026-10-07T15:29:00+05:30'},
      {on: ALL_ON, symbol: 'NIFTY', nowMs: at('2026-10-07', '22:00')});
    expect(fallback.lines).toEqual([]);
    expect(fallback.missing).toEqual(['support', 'resist', 'maxPain', 'pcr']);
    expect(fallback.note).toContain('not in this chain answer: Most put positions, Most call positions, Least paid out at expiry, Puts vs calls');
  });

  it('nothing on reads nothing; a stock has no chain; loading and a failed read are said, never drawn', () => {
    expect(oiOverlay(CHAIN, {on: OI_DEFAULT, symbol: 'NIFTY'})).toMatchObject({state: 'off', lines: [], note: ''});
    expect(oiOverlay(null, {on: ALL_ON, symbol: null})).toMatchObject({state: 'unavailable', note: `Option-chain levels: ${OI_NO_CHAIN}.`});
    expect(oiOverlay(null, {on: ALL_ON, symbol: 'NIFTY'})).toMatchObject({state: 'loading', lines: []});
    expect(oiOverlay(null, {on: ALL_ON, symbol: 'NIFTY', error: 'HTTP 503'}).note).toBe('Option chain of NIFTY 50 unavailable (HTTP 503); no OI levels drawn.');
    expect(oiSymbol(resolveView({kind: 'index', symbol: 'BANKNIFTY'}, []), null)).toBe('BANKNIFTY');
    expect(oiSymbol(resolveView({kind: 'stock', symbol: 'RELIANCE'}, []), null)).toBeNull();
    const pair = resolvePair({symbol: 'NIFTY26O1325200CE', exchange: 'NFO', underlying: 'NIFTY', kind: 'OPTION'});
    expect(oiSymbol(resolveView({kind: 'stock', symbol: 'NIFTY26O1325200CE', exchange: 'NFO'}, []), pair)).toBe('NIFTY');
  });

  it('an OI line keeps its title and axis label on the chart and passes the show filter', () => {
    const [line] = oiOverlay(CHAIN, {on: {...OI_DEFAULT, support: true}, symbol: 'NIFTY', nowMs: NOW}).lines;
    expect(priceLineOptions(line)).toMatchObject({price: 25000, title: 'PUT OI 25,000 · +4,12,300 today', axisLabelVisible: true});
    expect(drawnLines([line], {ideas: false, mine: false, labels: true, sessions: true})).toEqual([line]);
  });
});

describe('T-2320 the Option chain switches of the toolbar', () => {
  it('four switches, off by default, kept per viewer; they cannot be pressed on a chart without an index chain', () => {
    expect(chartToggleDefaults().oiOn).toEqual(OI_DEFAULT);
    expect(Object.values(OI_DEFAULT).every(v => v === false)).toBe(true);
    const group = s => toolbarButtons(chartToggleDefaults(), {oiSymbol: s}).find(g => g.id === 'oi').items;
    expect(group('NIFTY').map(b => [b.key, b.reason])).toEqual(OI_TOGGLES.map(t => [`oi:${t.id}`, '']));
    expect(group(null).every(b => b.reason === OI_NO_CHAIN)).toBe(true);
    const store = new Map();
    const storage = {getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v)};
    writeChartToggles(storage, flipToggle(chartToggleDefaults(), 'oi', 'support'));
    expect(readChartToggles(storage).oiOn).toEqual({...OI_DEFAULT, support: true});
  });

  it('each switched-on OI line has its Learn note, and the definitions cite NSE with the retrieved date', () => {
    const buttons = toolbarButtons({...chartToggleDefaults(), oiOn: ALL_ON}, {oiSymbol: 'NIFTY'});
    const notes = learnNotes(buttons, {});
    for (const t of OI_TOGGLES) expect(notes.find(n => n.key === `oi:${t.id}`)?.text).toBe(OI_LEARN[t.id]);
    for (const t of Object.values(OI_LEARN)) expect(t).toMatch(/not a signal/);
    // T-2323 (30 Oct study): the walls carry the measured result; the other figures were not measured
    for (const k of ['support', 'resist']) expect(OI_LEARN[k]).toContain(NOT_TESTED);
    for (const t of Object.values(OI_LEARN)) expect(t).toMatch(/not a signal/);
    expect(notes.some(n => n.key.startsWith('oi:'))).toBe(true);
    const src = read('lib/option-context.ts');   // T-2322: the definitions moved with the derivation
    expect(src).toContain('https://nsearchives.nseindia.com/global/content/regulations/NSEFOregulations.pdf');
    expect(src).toContain('https://www.nseindia.com/market-data/oi-spurts');
    expect(src).toMatch(/Retrieved 29 Oct 2026/);
    expect(src).toMatch(/T-2323/);
  });

  it('the page shows the OI note and the Help notes, no Option chain card (Options owns the walls, T-2507); the chart reads the chain only when a switch is on', () => {
    const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
    const t = chartToggleDefaults();
    const {schedule, calendar, staleSeconds} = configContext();
    const sec = hms => Math.floor(Date.parse(`2026-10-08T${hms}+05:30`) / 1000);
    const candles = Array.from({length: 30}, (_, i) => ({time: sec('09:15:00') + i * 300, open: 25100 + i, high: 25102 + i, low: 25098 + i, close: 25101 + i, volume: 0}));
    const d = deriveChart({payload: {symbol: 'NIFTY', candles, source: 'kite', levels: {}, is_index: true}, timeframe: '5minute', nowSec: sec('11:41:00'),
      config: {schedule, calendar, staleSeconds, rules: {}}, view, groupsOn: t.groupsOn});
    const oi = oiOverlay(CHAIN, {on: ALL_ON, symbol: 'NIFTY', nowMs: NOW, staleAfterS: 120});
    const noop = () => {};
    const html = render(<ChartsView d={{...d, lines: [...d.lines, ...oi.lines]}} view={view} sections={railSections({positions: []})} indices={indexPicks()} selectedKey="index:NIFTY"
      range="1D" timeframe="5minute" {...t} oiOn={ALL_ON} oiSymbol="NIFTY" oi={oi} loading={false} note="" readout="" showTable={false}
      symbolIdeas={[]} stockValue="" onSelect={noop} onStockChange={noop} onStockSubmit={noop} onRange={noop} onTimeframe={noop} onRefresh={noop}
      onFocusLevel={noop} onToggleTable={noop} onToggle={noop} chartSlot={<div />} />);
    expect(html).toMatch(/data-testid="live-chart-oi-note"[^>]*data-oi-state="ready"/);
    expect(text(html)).toContain('OI levels of NIFTY 50 (expiry 2026-10-13) from the option chain, as of 11:40');
    expect(html).not.toContain('data-testid="live-chart-oi-card"');   // T-2507: the walls' figures are the Options page's
    expect(text(html)).not.toMatch(/PCR \(OI\)|Most put OI 25,000/);
    expect(html).toMatch(/data-testid="live-chart-level"[^>]*aria-label="Focus chart on PUT OI 25,000/);
    expect(html).toMatch(/data-testid="live-chart-level"[^>]*title="[^"]*from the option chain, as of 11:40/);   // the source is the line's tooltip
    for (const t2 of OI_TOGGLES) {
      expect(html).toMatch(new RegExp(`data-toggle="oi:${t2.id}"[^>]*aria-pressed="true"`));
      expect(html).toMatch(new RegExp(`data-learn="oi:${t2.id}"`));
    }
    // T-3272: the OI figures come in the one chart view, only when a switch is on (T-3380: the rule, not the page's text)
    expect(oiAsked('NIFTY', ALL_ON)).toBe('NIFTY');
    expect(oiAsked('NIFTY', {...ALL_ON, [OI_TOGGLES[0].id]: false})).toBe('NIFTY');   // one switch is enough
    expect(oiAsked('NIFTY', Object.fromEntries(OI_TOGGLES.map(t => [t.id, false])))).toBe('');
    expect(oiAsked('NIFTY', chartToggleDefaults().oiOn)).toBe(Object.values(chartToggleDefaults().oiOn || {}).some(Boolean) ? 'NIFTY' : '');
    expect(oiAsked(null, ALL_ON)).toBe('');   // a stock: no OI read
  });
});
