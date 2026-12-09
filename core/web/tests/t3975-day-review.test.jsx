// Owner 19 Nov 2026: Trades > Day review: every idea of the day with what happened and a plain verdict, the strip, the filters and
// the CSV link. Fixed SIMULATED answer of GET /api/ideas/day-review/table; no network, no clock, no pixels. Fails on the old code:
// the page had no such tab.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {DayReviewBoard, DayTable, YourTrades, happenedLine, inOutTimes, ruleLabel, levelsLine, stripKpis, tableQuery, yourTradesOf} from '../components/trades/strategies/DayReview';
import {PAGE_TABS, pageTabs} from '../components/shell/nav.js';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const ROW = (o = {}) => ({row_key: 'idea:a', source: 'idea', name: 'Bank NIFTY DEC 62700 CE', kind: 'Index option', rule: 'Staged breakout', signal_at: '2026-11-19T13:00:00+05:30',
  alerted: true, alert_at: '2026-11-19T13:00:42+05:30', alert_lag_seconds: 42, state: 'Not decided', reason: '', entry: 410.5, stop_in_force: 380, stop_note: '380.00 (trailed up from 350.00 at 13:40)',
  target_1: 450, target_2: 480, target_3: null, best_price: 470, worst_price: 395, target_1_at: '2026-11-19T13:20:00+05:30', target_2_at: null, target_3_at: null, stop_at: null,
  exit_at: '2026-11-19T15:20:00+05:30', exit_reason: 'target 1 was reached', result_rupees_1_lot: 1180.5, result_basis: 'paper ledger, after costs', verdict: 'WORKED', verdict_words: 'Worked',
  taken: true, your_trade: 'you took this trade', ...o});
const TABLE = {schema: 'day_table/1', status: 'OK', session: '2026-11-19', label: 'PAPER / SIMULATED: 1 lot at the card entry', previous_session: '2026-11-18', later_session: null,
  outcome_basis: 'the nightly paper ledger (1 lot each, net after costs)', verdicts: {WORKED: 'Worked', FAILED: 'Failed', NOT_TRADABLE: 'Not tradable'},
  rows: [ROW(), ROW({row_key: 'lane:t', source: 'lane', name: 'BANKEX DEC 62000 PE', kind: 'Index option', rule: 'Index · intraday breakdown', alerted: false, alert_at: null, alert_lag_seconds: null,
    state: 'Not offered', reason: 'Not alerted: spread 2.4% (max 1%)', entry: null, stop_in_force: null, target_1: null, target_2: null, best_price: null, worst_price: null, target_1_at: null,
    exit_at: null, exit_reason: null, result_rupees_1_lot: null, result_basis: null, verdict: 'NOT_TRADABLE', verdict_words: 'Not tradable', taken: null, your_trade: null})],
  summary: {ideas: 2, alerted: 1, decided: 1, worked_pct: 100, failed_pct: 0, priced: 1, average_result_rupees_1_lot: 1180.5,
    by_kind: {'Index option': {ideas: 2, alerted: 1, decided: 1, worked_pct: 100, failed_pct: 0, priced: 1, average_result_rupees_1_lot: 1180.5}},
    by_rule: {'Staged breakout': {ideas: 1, alerted: 1, decided: 1, worked_pct: 100, failed_pct: 0, priced: 1, average_result_rupees_1_lot: 1180.5}}}};

describe('Trades > Day review', () => {
  it('is a tab next to Open and History', () => {
    expect(PAGE_TABS.trades.map(t => t.label)).toEqual(['Open', 'History', 'Day review', 'Strategies', 'Holdings']);
    expect(pageTabs('/trades', '?tab=day').find(t => t.active).label).toBe('Day review');
  });
  it('lists every idea with its verdict, what happened and the reason it was not offered', () => {
    const words = text(render(<DayTable table={TABLE} />));
    expect(words).toMatch(/Bank NIFTY Dec 62700 Call/);   // T-4309 item 3: one contract style
    expect(words).not.toMatch(/DEC 62700 CE/);
    expect(words).toMatch(/target 1 13:20/);
    expect(words).toMatch(/BANKEX Dec 62000 Put/);
    expect(words).toMatch(/Not alerted: spread 2\.4% \(max 1%\)/);
    expect(words).toMatch(/Worked/);
    expect(words).toMatch(/Not tradable/);
    expect(words).toMatch(/PAPER \/ SIMULATED/);
    expect(words).not.toMatch(CODE);
    expect(render(<DayTable table={{...TABLE, rows: []}} />)).toContain('data-testid="day-empty"');
  });
  it('says what happened in time order and the levels in one line', () => {
    expect(happenedLine(ROW())).toBe('target 1 13:20 · ended 15:20: target 1 was reached · best 470.00, worst 395.00 after entry');
    expect(happenedLine(ROW({alerted: false, target_1_at: null, exit_at: null, exit_reason: null, best_price: null, worst_price: null}))).toBe('—');
    expect(happenedLine(ROW({target_1_at: null, exit_at: null, exit_reason: null, best_price: null, worst_price: null}))).toBe('Not decided yet');
    // T-4272: an undecided row's "what happened" no longer says "Not decided yet" beside a verdict of its own
    expect(happenedLine(ROW({verdict: 'UNDECIDED', target_1_at: null, exit_at: null, exit_reason: null, best_price: null, worst_price: null}))).toBe('Outcome not stored yet');
    expect(levelsLine(ROW())).toBe('entry 410.50 · stop 380.00 (trailed up from 350.00 at 13:40) · T1 450.00 · T2 480.00');
  });
  it('draws the strip, the filters, the day buttons and the CSV link of the chosen cut', () => {
    expect(stripKpis(TABLE).map(k => k.id)).toEqual(['ideas', 'worked', 'failed', 'average']);
    expect(stripKpis(TABLE)[1]).toMatchObject({value: '100%', change: 'of 1 alerted and decided'});
    const html = render(<DayReviewBoard table={TABLE} filters={{verdict: 'WORKED'}} csvHref="/api/ideas/day-review/table.csv?session=2026-11-19&verdict=WORKED" />);
    expect(html).toContain('data-testid="day-csv"');
    expect(html).toContain('table.csv?session=2026-11-19&amp;verdict=WORKED');
    expect(html).toContain('data-testid="day-filter-verdict"');
    const tag = id => html.match(new RegExp(`<button[^>]*data-testid="${id}"[^>]*>`))[0];
    expect(tag('day-prev')).not.toMatch(/disabled/);   // an earlier day exists
    expect(tag('day-next')).toMatch(/disabled/);       // this is the latest one
  });
  it('T-4273: a share of the decided ones says how many were decided and how many alerted are not yet', () => {
    const table = {...TABLE, summary: {...TABLE.summary, alerted: 6, decided: 2,
      by_kind: {Stock: {ideas: 18, alerted: 6, decided: 2, worked_pct: 100, failed_pct: 0, priced: 2, average_result_rupees_1_lot: 2263.99}}}};
    expect(stripKpis(table)[1].change).toBe('of 2 alerted and decided; 4 alerted not decided yet');
    const html = text(render(<DayReviewBoard table={table} />));
    expect(html).toContain('100% of 2; 4 alerted not decided yet');   // old code: a bare "100%"
    expect(html).toContain('0% of 2');
  });
  it('says so while loading and when the read failed', () => {
    expect(render(<DayReviewBoard table={null} loading />)).toContain('day-loading');
    // live 9 Dec: the service answered 503; the page says so in plain words with Retry, never an HTTP code, never an endless loader
    const failed = render(<DayReviewBoard table={null} error="HTTP 503" onRetry={() => {}} />);
    expect(failed).toContain('day-unreadable');
    expect(failed).toContain('data-control="retry"');
    expect(failed).not.toContain('day-loading');
    expect(text(failed)).toMatch(/Could not read the day’s ideas/);
    expect(text(failed)).not.toMatch(/503|HTTP/);
    // a failed filter read is said, not shown as the unfiltered table
    expect(render(<DayReviewBoard table={TABLE} filters={{verdict: 'WORKED'}} filterError="unreadable" />)).toContain('day-filter-unreadable');
    expect(render(<DayReviewBoard table={TABLE} />)).not.toContain('day-filter-unreadable');
  });
  it('a row shows the rule by its trader name and does not say the same reason twice', () => {
    const row = ROW({rule: 'Scenario - scenario s2a', state: 'Paper only: no edge yet', reason: 'Paper only: no edge yet', alerted: false, alert_at: null});
    const words = text(render(<DayTable table={{...TABLE, rows: [row]}} />));
    expect(words).toContain('Pullback short in a rising market');
    expect(words).not.toMatch(/scenario s2a/i);
    expect(words.match(/Paper only: no edge yet/g)).toHaveLength(1);
  });
  it('T-4309 item 5: a rule key shows its trader name, never the code-style id', () => {
    expect(ruleLabel('Scenario - scenario s2a')).toBe('Scenario - Pullback short in a rising market');
    expect(ruleLabel('Rule not stored')).toBe('Rule not stored');
    expect(ruleLabel('Intraday 44ema pullback')).not.toMatch(/44ema/);
  });
  it('builds the query with only what is set', () => {
    expect(tableQuery({})).toBe('');
    expect(tableQuery({session: '2026-11-19', verdict: 'WORKED', kind: ''})).toBe('?session=2026-11-19&verdict=WORKED');
  });
  it('lists your own closed trades of the day, each opening its trade file', () => {
    const view = {parts: {closed: {state: 'ok', rows: [{id: 'c1', day: '2026-11-19', name: 'NIFTY 17th w NOV 25000 CE', entry: 100, exit: 120, entry_at: '2026-11-19T09:30:00+05:30',
      exit_at: '2026-11-19T10:10:00+05:30', net: 2500, word: 'won'}, {id: 'c2', day: '2026-11-18', name: 'X', net: -1, word: 'lost'}]}}};
    const rows = yourTradesOf(view, '2026-11-19');
    expect(rows.map(r => r.id)).toEqual(['c1']);
    const html = render(<YourTrades rows={rows} />);
    expect(html).toContain('href="/trades?trade=c1"');
    expect(text(html)).toMatch(/100\.00 → 120\.00 · 09:30–10:10/);
    expect(render(<YourTrades rows={[]} />)).toContain('day-no-trades');
    // T-4309 item 4: a trade entered the day before names both days
    expect(inOutTimes('2026-11-18T14:06:00+05:30', '2026-11-19T09:29:00+05:30')).toBe('Wed 14:06 – Thu 09:29');
    expect(inOutTimes('2026-11-19T09:30:00+05:30', '2026-11-19T10:10:00+05:30')).toBe('09:30–10:10');
    expect(yourTradesOf({parts: {closed: {state: 'unreadable'}}}, '2026-11-19')).toEqual([]);
  });
});
