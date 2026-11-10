// T-3284 (owner 9 Nov 2026: "we needed to refactor the code, not change them totally"): the Trades rebuild dropped the
// equity and drawdown chart and the Performance figures. They are back on the new Trades page from the Trades view's
// results part `performance` (the old components moved back, not redesigned). Fixed SIMULATED view, static render, no
// pixels. Fails on the old code: no Performance card and no equity chart on the page.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/personal-trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {TradesView} = await import('../components/trades/TradesPage.jsx');
const {default: Performance} = await import('../components/trades/Performance.jsx');

const NOW = Date.parse('2026-11-06T11:00:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
const PERF = {
  figures: {net_pnl: {value: 200, n: 3, n_missing_costs: 0, partial_value: 200}, win_rate: {value: 0.6667, n: 3, ci95: null},
    expectancy: {value: null, n: 3, reason: 'LOW_SAMPLE', min_n: 20}, expectancy_r: {value: null, n: 2, reason: 'LOW_SAMPLE', min_n: 20},
    profit_factor: {value: null, n: 3, reason: 'LOW_SAMPLE', min_n: 20}, charges: {value: 120, n: 3, drag_pct_of_gross: 3.2}},
  max_drawdown: {value: -1500, n: 3}, streaks: {longest_loss: 1, longest_win: 1, n: 3}, r_unknown: 1,
  equity: [{at: '2026-11-02T11:05:00+05:30', date: '2026-11-02', equity: 1000, drawdown: 0, id: 'a'},
    {at: '2026-11-03T11:05:00+05:30', date: '2026-11-03', equity: -500, drawdown: -1500, id: 'b'},
    {at: '2026-11-04T11:05:00+05:30', date: '2026-11-04', equity: 200, drawdown: -800, id: 'c'}],
  days: [{date: '2026-11-02', net: 1000, cumulative: 1000, drawdown: 0, trades: 1}]};
const VIEW = {rev: 'e1', builtAt: '2026-11-06T11:00:00+05:30', parts: {open: {state: 'ok', rows: []}, closed: {state: 'ok', rows: []},
  results: {state: 'ok', row: {trades: 3}, performance: PERF, by_type: [], losing: []}}};

describe('T-3284 the Trades page keeps its Performance figures and equity chart', () => {
  it('draws the Performance card with the figures and the equity and drawdown chart', () => {
    const html = renderWithQuery(<TradesView tab="history" view={VIEW} loading={false} error="" now={NOW} selectedId={null} onSelect={() => {}}
      onSync={() => {}} syncing={false} syncMsg="" onSetPlan={async () => ({})} />);
    expect(html).toContain('data-testid="performance"');
    expect(html).toContain('data-testid="equity-chart"');
    const t = text(html);
    for (const part of ['Max drawdown −₹1,500.00', 'Charges ₹120.00', 'Longest losing streak 1', 'Profit factor — needs n ≥ 20 (have 3)',
      'Win rate 67%', 'Daily figures (1)']) expect(t).toContain(part);
  });
  it('a closed chart says nothing is drawn; too few trades says so, never a flat line', () => {
    expect(renderWithQuery(<Performance perf={PERF} initialOpen={false} />)).not.toContain('data-testid="equity-chart"');
    expect(text(renderWithQuery(<Performance perf={{...PERF, equity: PERF.equity.slice(0, 1)}} initialOpen />)))
      .toContain('needs at least 2 closed trades');
  });
});
