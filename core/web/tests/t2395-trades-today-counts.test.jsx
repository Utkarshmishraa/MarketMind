// T-2395 (live 30 Oct 09:42, /personal-trades at 375 px): the Today tiles read 'Rule broken 20 trades · no stop: 4' with
// one trade today, and the Sync now / Rule broken / No stop row overlapped. Root cause: ruleCounts and the list's red
// chips counted every lane, the History range's earlier trades included, on a page titled Today; the action line was a
// fixed no-wrap line at every width. Fails on the old code: Today counts today's rows (open, carried, closed today),
// History its own rows, and the action line wraps on a phone. SIMULATED trades, fixed clock; behaviour only, no pixels.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import {configContext} from './support/config-context.js';
import {buildLanes} from '../components/personal/model.js';
import {PersonalTradesView} from '../components/personal/PersonalTrades.jsx';
import {ruleCounts, tradesKpis} from '../components/personal/trades-kpis.jsx';

const config = configContext();
const D = '2026-10-30', BEFORE = '2026-10-29';
const at = (hms, day = D) => new Date(Date.parse(`${day}T${hms}+05:30`)).toISOString();
const NOW = Date.parse(`${D}T11:45:00+05:30`);
const ctx = {config, now: NOW, phone: true, day: {entries_today: 1}, learn: false, strip: {}};
const check = (id, status) => ({id, label: id, status, detail: ''});
// one closed leg today that broke the exit-at-stop rule
const leg = (id, day, broken) => ({id, status: 'CLOSED', tradingsymbol: `NIFTY26N09229${id}CE`, display_name: `NIFTY NOV 22900 CE ${id}`, underlying: 'NIFTY',
  option_type: 'CE', kind: 'OPTION', exchange: 'NFO', product: 'MIS', side: 'BUY', entry_at: at('09:44:00', day), exit_at: at('09:52:00', day),
  entry_price: 92.6, exit_price: 71.8, quantity: 65, lots: 1, lot_size: 65, net_pnl: -1410.87, net_since_entry: -1410.87, stop: 76.6, stop_source: 'MIA_RULE',
  review: {verdict: broken ? 'RULES_BROKEN' : 'PARTLY_CHECKED', broken: broken ? ['exitStop'] : [], learn: '', checks: [check('stop', 'KEPT'), check('exitStop', broken ? 'BROKEN' : 'KEPT')]}});
const TODAY = leg('T1', D, true);
const EARLIER = ['E1', 'E2', 'E3', 'E4'].map(id => leg(id, BEFORE, true));
const lanes = buildLanes({positions: {items: []}, trades: {items: [TODAY, ...EARLIER]}, now: NOW});
const chipCount = html => Object.fromEntries([...html.matchAll(/data-filter="(broken|nostop)"[^>]*>[^<]*?(\d+)<\/button>/g)].map(m => [m[1], Number(m[2])]));

describe('T-2395 the Today counts are today\'s legs', () => {
  it('fixture: one leg closed today, four earlier', () => {
    expect(lanes.closedToday.map(r => r.id)).toEqual(['T1']);
    expect(lanes.earlier).toHaveLength(4);
  });
  it('the Rule broken tile counts today\'s legs only', () => {
    expect(ruleCounts(lanes, ctx)).toEqual({broken: 1, noStop: 0});
    const tile = tradesKpis({day: {trades: 1, wins: 0, losses: 1}, strip: {}, lanes, ctx}).find(k => k.id === 'broken');
    // T-2507 C: the tile names the rule ("Exit past stop ×1"); today's one broken leg, never the range's five
    expect(tile).toMatchObject({label: 'Rules broken', numeric: 1});
    expect(tile.value).toMatch(/×1$/);
  });
  it('the red chips count the rows their tab lists: Today today\'s, History the range', () => {
    expect(ruleCounts(lanes, ctx, 'history')).toEqual({broken: 5, noStop: 0});
    const view = tab => renderToStaticMarkup(<PersonalTradesView tab={tab} kpis={[]} lanes={lanes} range={{from: '2026-10-01', to: D}} viewed={new Set()} errors={{}}
      strip={{}} ctx={ctx} />);
    expect(chipCount(view('today'))).toEqual({broken: 1, nostop: 0});
    expect(chipCount(view('history'))).toEqual({broken: 5, nostop: 0});
  });
});

describe('T-2395 the Sync now / Rule broken / No stop line wraps on a phone', () => {
  const css = readFileSync(path.join(__dirname, '../components/personal/PersonalTrades.module.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  it('the action line is its own class and wraps in the phone query, its controls never shrinking below their words', () => {
    const html = renderToStaticMarkup(<PersonalTradesView tab="today" kpis={[]} lanes={lanes} viewed={new Set()} errors={{}} strip={{}} ctx={ctx} />);
    expect(html).toMatch(/class="[^"]*lactions[^"]*"[^>]*>\s*<button[^>]*data-control="sync"/);
    const phone = [...css.matchAll(/@media \(max-width: 599px\)[^{]*\{((?:[^{}]*\{[^{}]*\})*)[^{}]*\}/g)].map(m => m[1]).join('\n');
    expect(phone).toMatch(/\.lactions\s*\{[^}]*flex-wrap:\s*wrap/);
    expect(phone).toMatch(/\.lactions > \*\s*\{[^}]*flex:\s*0 0 auto/);
  });
});
