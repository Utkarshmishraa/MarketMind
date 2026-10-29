// T-1928 (live 29 Oct 11:00: Trades took 6.5-11.6 s to "finish" while its slowest read took about 290 ms). Measured live
// in a tab of its own over 10 quiet seconds: 6 long tasks of 52-80 ms, each right after the 1 s live-price answer, and
// about 10,300 Intl formatters built (Number#toLocaleString 5,664, new Intl.DateTimeFormat 3,619, Date#toLocale*String
// 1,035). Each build costs about 30-100 us in Chrome; a kept formatter formats in about 2 us. Root cause: the page's
// formatters (lib/ist-format.js, lib/personal-trades.js, the Trades model and cards) built a new ICU formatter on every
// call, and riskFirst rebuilt two row views on every sort comparison. Now the one kept-formatter cache
// (lib/ui-core/intl-cache.js) formats with the same text, and each row's view is built once per sort.
// Fixed clock (Thu 8 Oct 2026 11:45 IST, a trading day); every position below is SIMULATED.
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {configContext} from './support/config-context.js';

const count = vi.hoisted(() => ({rowView: 0}));
vi.mock('../components/personal/model.js', async (original) => {
  const real = await original();
  return {...real, rowView: (...args) => { count.rowView += 1; return real.rowView(...args); }};
});

const {buildLanes, stripFigures} = await import('../components/personal/model.js');
const {PersonalTradesView, riskFirst} = await import('../components/personal/PersonalTrades.jsx');
const {tradesKpis} = await import('../components/personal/trades-kpis.jsx');
const {formatDate, formatNumber} = await import('../lib/ui-core/intl-cache.js');
const {istClock, istDate, istDateKey, istDateTimeLong, istDateWeekday} = await import('../lib/ist-format.js');
const {fmtDateTime, fmtInt, fmtRupees, fmtTime} = await import('../lib/personal-trades.js');
const {istHMS} = await import('../components/personal/execution.js');

const config = configContext();
const D = '2026-10-08';
const at = hms => new Date(Date.parse(`${D}T${hms}+05:30`)).toISOString();
const NOW = Date.parse(`${D}T11:45:00+05:30`);
const OPEN = {
  id: 'T2', status: 'OPEN', tradingsymbol: 'NIFTY26O1325200CE', display_name: 'NIFTY 13th w OCT 25200 CE', underlying: 'NIFTY', option_type: 'CE',
  kind: 'OPTION', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 65, lots: 1, lot_size: 65, avg_price: 118.20, anchor_entry: 118.20,
  ltp: 131.60, pnl: 871, unrealised: 871, gross_since_entry: 871, pnl_today: 871, opened_at: at('11:05:00'), price_at: at('11:44:59'),
  underlying_ltp: 25210.5, user_plan: {stop: 104, set_at: at('11:30:00'), source: 'USER'},
  risk_now: {stop: 104, stop_source: 'USER', risk_at_stop: 980.4, r_multiple_now: 1.31},
  time_facts: {plan_exit_at: `${D}T15:15+05:30`, minutes_before: 20, mis_applies: false, mis_note: 'NRML: not auto squared off', fo_close_at: '15:40'},
  events: [],
};
const POSITIONS = {as_of: at('11:44:58'), sync: {last_ok_sync_at: at('11:44:56')}, day: {realised: 0, unrealised: 1300, open_legs: 3},
  items: [OPEN, {...OPEN, id: 'T3', tradingsymbol: 'NIFTY26O1325100PE', option_type: 'PE', ltp: 74.1, gross_since_entry: -120, risk_now: {stop: null}, user_plan: null},
    {...OPEN, id: 'T4', tradingsymbol: 'BANKNIFTY26OCT56500PE', underlying: 'BANKNIFTY', ltp: 205, gross_since_entry: 450}]};
const CLOSED = {id: 'C1', status: 'CLOSED', tradingsymbol: 'NIFTY26O1325050PE', display_name: 'NIFTY 13th w OCT 25050 PE', kind: 'OPTION', option_type: 'PE',
  side: 'BUY', entry_at: at('10:02:00'), exit_at: at('10:40:00'), entry_price: 80.75, exit_price: 98.3, quantity: 65, lot_size: 65,
  net_since_entry: 1078.91, gross_since_entry: 1140.75, r_net: 1.9, stop: 72};

function view() {
  const lanes = buildLanes({positions: POSITIONS, trades: {items: [CLOSED]}, now: NOW});
  const strip = stripFigures({day: POSITIONS.day, positions: POSITIONS.items, sync: POSITIONS.sync, now: NOW, staleSeconds: 30});
  const ctx = {config, now: NOW, day: POSITIONS.day, learn: false, strip};
  const kpis = tradesKpis({day: POSITIONS.day, strip, lanes, ctx});
  return renderToStaticMarkup(<PersonalTradesView kpis={kpis} lanes={lanes} strip={strip} selectedId="T2" view="trades" viewed={new Set()} errors={{}}
    range={{from: '2026-09-08', to: D}} ctx={ctx} />);
}

// counts every formatter the page builds: the Intl constructors and the toLocale*String calls that build one inside
function countFormatterBuilds() {
  const built = {n: 0};
  const IntlNumber = Intl.NumberFormat, IntlDate = Intl.DateTimeFormat;
  vi.spyOn(Intl, 'NumberFormat').mockImplementation(function NumberFormat(...a) { built.n += 1; return new IntlNumber(...a); });
  vi.spyOn(Intl, 'DateTimeFormat').mockImplementation(function DateTimeFormat(...a) { built.n += 1; return new IntlDate(...a); });
  for (const [proto, name] of [[Number.prototype, 'toLocaleString'], [Date.prototype, 'toLocaleString'], [Date.prototype, 'toLocaleTimeString'], [Date.prototype, 'toLocaleDateString']]) {
    const real = proto[name];
    vi.spyOn(proto, name).mockImplementation(function counted(...a) { built.n += 1; return real.apply(this, a); });
  }
  return built;
}
afterEach(() => vi.restoreAllMocks());

describe('T-1928: a Trades render builds no formatter once the page is drawn', () => {
  beforeEach(() => { count.rowView = 0; });

  it('the second render of the Today view builds 0 formatters (old code: about 200 every render)', () => {
    view();                         // the first render builds each kept formatter once
    const built = countFormatterBuilds();
    const html = view();            // the next second's render: the same text, nothing built
    expect(html).toContain('NIFTY 13th w OCT 25200 CE');
    expect(built.n).toBe(0);
  });

  it('riskFirst builds each row view once (old code: two per sort comparison plus one per row)', () => {
    const lanes = buildLanes({positions: POSITIONS, trades: {items: []}, now: NOW});
    const ctx = {config, now: NOW, strip: {}};
    count.rowView = 0;
    const order = riskFirst(lanes.open, ctx);
    expect(order.map(r => r.id)).toEqual(['T3', 'T4', 'T2']);   // no stop first (watch before info), then the biggest loss
    expect(count.rowView).toBe(lanes.open.length);
  });
});

describe('T-1928: the kept formatters write exactly what toLocaleString wrote', () => {
  const times = [NOW, Date.parse('2026-10-08T23:59:59+05:30'), Date.parse('2026-03-01T00:00:00Z'), Date.parse('2026-09-30T18:29:59Z')];
  it('numbers', () => {
    for (const v of [0, -0.005, 1234.5, -98765.4321, 12345678.9, 0.1, 25210.55]) {
      for (const o of [undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2}, {maximumFractionDigits: 0}, {maximumFractionDigits: 1}]) {
        expect(formatNumber(v, 'en-IN', o)).toBe(v.toLocaleString('en-IN', o));
      }
    }
    expect(fmtInt(1234567)).toBe((1234567).toLocaleString('en-IN'));
    expect(fmtRupees(-1234.5)).toBe(`−₹${(1234.5).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}`);
  });
  it('IST times and dates', () => {
    const opts = {timeZone: 'Asia/Kolkata', hourCycle: 'h23'};
    for (const t of times) {
      const d = new Date(t);
      expect(istClock(t)).toBe(d.toLocaleString('en-GB', {...opts, hour: '2-digit', minute: '2-digit'}));
      expect(istClock(t, true)).toBe(d.toLocaleString('en-GB', {...opts, hour: '2-digit', minute: '2-digit', second: '2-digit'}));
      expect(istDate(t)).toBe(d.toLocaleString('en-GB', {...opts, day: 'numeric', month: 'short'}).replace(/\bSept\b/, 'Sep'));
      expect(istDateWeekday(t)).toBe(d.toLocaleString('en-GB', {...opts, weekday: 'short', day: 'numeric', month: 'short'}).replace(',', '').replace(/\bSept\b/, 'Sep'));
      expect(istDateTimeLong(t)).toBe(d.toLocaleString('en-GB', {...opts, day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'}));
      expect(istDateKey(t)).toBe(d.toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'}));
      expect(fmtTime(t)).toBe(d.toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false}));
      expect(fmtDateTime(t)).toBe(`${d.toLocaleDateString('en-IN', {timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short'})} ${fmtTime(t)}`);
      expect(istHMS(new Date(t).toISOString())).toBe(d.toLocaleTimeString('en-GB', {timeZone: 'Asia/Kolkata', hour12: false}));
      expect(formatDate(d, 'en-GB', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short'})).toBe(d.toLocaleDateString('en-GB', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short'}));
    }
  });
});
