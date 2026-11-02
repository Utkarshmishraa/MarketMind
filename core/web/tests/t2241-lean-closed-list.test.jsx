// T-2241: Trades reads the lean closed-trades list (`view=list`, ETag / 304) and each selected closed trade's whole file
// from GET /api/trades/personal/closed/{id}. The list rows, chips, closed summary, KPI rule counts and Performance's R
// buckets and rule adherence work on the lean rows; the selected trade shows its cards from the whole file. Fails on the
// old code: no view=list, no If-None-Match / 304 reuse, no per-trade read, no detail merge, no lean-row placeholder.
// Every body here is SIMULATED (Tracker API shape).
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { configContext } from './support/config-context.js';
import { buildLanes, closedSummary, rBuckets, ruleAdherence, rowChip } from '../components/personal/model.js';
import { ruleCounts } from '../components/personal/trades-kpis.jsx';
import { PersonalTradesView } from '../components/personal/PersonalTrades.jsx';
import { tradeCards } from '../components/personal/TradeFile.jsx';
import { clearTradeValidators, getPersonalTrade, getPersonalTrades, withTradeDetail } from '../lib/personal-trades';

const config = configContext();
const D = '2026-10-08';
const at = hms => new Date(Date.parse(`${D}T${hms}+05:30`)).toISOString();
const NOW = Date.parse(`${D}T15:00:00+05:30`);
const ctx = { config, now: NOW, day: { entries_today: 1 }, learn: false, strip: {} };
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

const CHECKS = [
  { id: 'stop', label: 'Stop recorded at entry', status: 'KEPT', detail: 'MIA rule stop 76.60' },
  { id: 'window', label: 'Entry inside 09:15–15:15', status: 'KEPT', detail: 'entry 09:44' },
  { id: 'exitStop', label: 'Exit at or before the stop', status: 'BROKEN', detail: 'exit 71.80 was 4.80 pts past the stop 76.60' },
];
// the whole leg (the per-trade read's item) and the lean row the list read sends for it (trade_tracker LIST_FIELDS)
const FULL = {
  id: 'C2', source: 'PERSONAL', tradingsymbol: 'NIFTY26O1325150CE', name: 'NIFTY26O1325150CE', underlying: 'NIFTY', option_type: 'CE',
  kind: 'OPTION', exchange: 'NFO', product: 'MIS', side: 'BUY', strike: 25150, expiry: '2026-10-13', carried: false,
  entry_at: at('09:44:00'), exit_at: at('09:52:00'), entry_price: 92.6, exit_price: 71.8, quantity: 65, lot_size: 65,
  gross_since_entry: -1352, gross_since_entry_reason: null, gross_since_entry_basis: 'FIFO fills', charges_since_entry: 58.87,
  charges_since_entry_reason: null, charges_since_entry_basis: 'broker charges', net_since_entry: -1410.87, net_since_entry_reason: null,
  r_multiple: -1.3, r_gross: -1.3, r_net: -1.36, stop: 76.6, stop_source: 'MIA_RULE', events: ['STOP_HIT'],
  levels_at_entry: { stop: 76.6, targets: [98.25], method: 'atr' },
  fills: [{ time: at('09:44:00'), side: 'BUY', qty: 65, price: 92.6, trade_id: 't1', order_id: 'o1', effect: 'OPEN' }], fill_count: 1,
  execution: { status: 'AVAILABLE', lesson: 'Your sell waited 58 s.', entries: [], exits: [] },
  review: { verdict: 'RULES_BROKEN', broken: ['exitStop'], learn: 'Exit past the stop cost ₹312.00.', checks: CHECKS },
  rev: 'abc123def456',
};
const LEAN_KEYS = ['id', 'source', 'tradingsymbol', 'name', 'kind', 'underlying', 'side', 'product', 'entry_at', 'exit_at', 'option_type',
  'expiry', 'strike', 'exchange', 'carried', 'r_multiple', 'r_net', 'stop', 'stop_source', 'gross_since_entry', 'gross_since_entry_reason',
  'net_since_entry', 'net_since_entry_reason', 'charges_since_entry_reason', 'rev'];
const LEAN = { ...Object.fromEntries(LEAN_KEYS.map(k => [k, FULL[k]])), view: 'list',
  review: { verdict: 'RULES_BROKEN', checks: CHECKS.map(({ id, status }) => ({ id, status })) } };
const LIST_BODY = { items: [LEAN], check_labels: Object.fromEntries(CHECKS.map(c => [c.id, c.label])), execution_summary: { text: 'Exits that waited more than 30 s: 1 of 1.' } };

const res = (body, status = 200, etag = null) => ({ ok: status >= 200 && status < 300, status, json: async () => body,
  headers: { get: name => (name.toLowerCase() === 'etag' ? etag : null) } });

describe('T-2241 the lean closed-trades read', () => {
  it('asks for view=list, then re-reads with If-None-Match and reuses the body on 304', async () => {
    clearTradeValidators();
    const f = vi.fn()
      .mockResolvedValueOnce(res(LIST_BODY, 200, '"trades-list-1"'))
      .mockResolvedValueOnce(res(null, 304, '"trades-list-1"'));
    const first = await getPersonalTrades({ from: '2026-09-08', to: D, view: 'list' }, f);
    const again = await getPersonalTrades({ from: '2026-09-08', to: D, view: 'list' }, f);
    expect(f.mock.calls[0][0].endsWith(`/api/trades/personal/closed?from=2026-09-08&to=${D}&view=list`)).toBe(true);
    expect(f.mock.calls[0][1].headers['If-None-Match']).toBeUndefined();
    expect(f.mock.calls[1][1].headers['If-None-Match']).toBe('"trades-list-1"');
    expect(again).toEqual(first);
    // the check labels sent once are back on each row's checks (Performance's rule adherence names them)
    expect(first.items[0].review.checks.map(c => c.label)).toEqual(CHECKS.map(c => c.label));
    expect(first.executionSummary.text).toMatch(/1 of 1/);
  });
  it('reads one closed trade from the per-trade route', async () => {
    clearTradeValidators();
    const f = vi.fn().mockResolvedValue(res({ item: FULL }, 200, '"trade-1"'));
    expect(await getPersonalTrade('C2', f)).toEqual(FULL);
    expect(f.mock.calls[0][0]).toMatch(/\/api\/trades\/personal\/closed\/C2$/);
  });
  it('lays the whole file over its row only when the revs match', () => {
    const body = { items: [LEAN] };
    expect(withTradeDetail(body, FULL).items[0]).toMatchObject({ execution: FULL.execution, view: 'full' });
    expect(withTradeDetail(body, { ...FULL, rev: 'older' })).toBe(body);
    expect(withTradeDetail(body, null)).toBe(body);
  });
});

describe('T-2241 the screens on lean rows', () => {
  const items = withTradeDetail({ items: [LEAN] }, null).items.map(t => ({ ...t, review: { ...t.review, checks: t.review.checks.map(c => ({ ...c, label: LIST_BODY.check_labels[c.id] })) } }));
  const lanes = buildLanes({ positions: { items: [] }, trades: { items }, now: NOW });
  it('list row, chips, summary, KPI counts and Performance figures are the same as from the whole leg', () => {
    const whole = buildLanes({ positions: { items: [] }, trades: { items: [FULL] }, now: NOW });
    expect(rowChip(lanes.closedToday[0], ctx)).toEqual(rowChip(whole.closedToday[0], ctx));
    expect(rowChip(lanes.closedToday[0], ctx).word).toBe('RULE BROKEN');
    expect(closedSummary(lanes.closedToday)).toEqual(closedSummary(whole.closedToday));
    expect(ruleCounts(lanes, ctx)).toEqual(ruleCounts(whole, ctx));
    expect(rBuckets(items)).toEqual(rBuckets([FULL]));
    expect(ruleAdherence(items)).toEqual(ruleAdherence([FULL]));
  });
  it('the selected lean row says its file is being read, then shows the cards from the whole file', () => {
    const cardsText = cards => text(renderToStaticMarkup(<>{cards.map(c => <article key={c.id} data-card={c.id}>{c.title}{c.body}{c.detail || null}</article>)}</>));
    const waiting = tradeCards(lanes.closedToday[0], ctx);
    expect(waiting.map(c => c.id)).toEqual(['file']);
    expect(cardsText(waiting)).toMatch(/Reading this trade's file/);
    expect(cardsText(tradeCards(lanes.closedToday[0], { ...ctx, tradeFileError: 'Trade Tracker unreachable' }))).toMatch(/Could not read this trade's file Details Trade Tracker unreachable/);   // T-2560: the raw reason only under Details
    const merged = buildLanes({ positions: { items: [] }, trades: withTradeDetail({ items }, FULL), now: NOW });
    const full = tradeCards(merged.closedToday[0], ctx);
    expect(full.map(c => c.id)).toEqual(tradeCards(buildLanes({ positions: { items: [] }, trades: { items: [FULL] }, now: NOW }).closedToday[0], ctx).map(c => c.id));
    expect(full.length).toBeGreaterThan(1);
    expect(cardsText(full)).not.toMatch(/Reading this trade's file/);
    expect(cardsText(full)).toMatch(/Exit past the stop cost/);   // the full review's lesson, from the per-trade read
    // the page passes the read's error to the cards and still draws the list from the lean rows
    const page = text(renderToStaticMarkup(<PersonalTradesView lanes={lanes} range={{ from: '2026-09-08', to: D }} selectedId="C2" viewed={new Set()} errors={{}} strip={{}} ctx={ctx} />));
    expect(page).toMatch(/RULE BROKEN/);
  });
});
