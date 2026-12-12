// Owner 9 Nov 2026 ("refactor, not change"; restore every lost feature): Trades gets back the period buttons on
// Performance (today / week / month / all), the trading calendar, the trade R buckets, the rule adherence, "What to
// fix", the gave-back record, "Your day vs the ideas", the whole list of alerts on your trades, the manual trade journal
// and "Track with this plan". Old behaviour (9 Nov rebuild): none of these cards or buttons. Fixed SIMULATED bodies, a
// fixed clock, static render; no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {TradesView} = await import('../components/trades/TradesPage.jsx');
const {historyCards, PeriodButtons} = await import('../components/trades/history/history-cards.jsx');
const {Adherence, FixList, GaveBack, RBuckets} = await import('../components/trades/history/HistoryCards.jsx');
const {default: TradingCalendar} = await import('../components/trades/history/TradingCalendar.jsx');
const {DayVsIdeasView} = await import('../components/trades/history/DayAndAlerts.jsx');
const {formProblem} = await import('../components/trades/history/ManualJournal.jsx');
const {adoptOffer, runAdopt, TrackWithPlanForm} = await import('../components/trades/TrackWithPlan.jsx');
const {ANALYTICS_PATH, coverageLine, periodPerf} = await import('../components/trades/history/history-model.js');

const NOW = Date.parse('2026-11-06T11:00:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim();
const metric = (value, n = 3) => ({value, n});
const DATA = {period: {name: 'month', from: '2026-11-01', to: '2026-11-06'},
  coverage: {trades: 3, sessions: 2, pnl_unknown: 0, r_unknown: 1},
  overview: {net_pnl: metric(200), win_rate: metric(0.5), expectancy: metric(66.7), expectancy_r: metric(0.4),
    profit_factor: metric(1.4), charges: {value: 120, n: 3}, max_drawdown: {value: -300, n: 3}, streaks: {longest_loss: 1, n: 3}},
  equity: [{date: '2026-11-03', equity: -300, drawdown: -300}, {date: '2026-11-05', equity: 200, drawdown: 0}],
  calendar: [{date: '2026-11-03', net_pnl: -300, n_trades: 1}, {date: '2026-11-05', net_pnl: 500, n_trades: 2}],
  booked_calendar: {days: [{date: '2026-11-05', net_pnl: 500, gross: 560, charges: 60, n_sells: 2}], months: [{month: '2026-11', net_pnl: 200}]},
  r_buckets: {rows: [{key: 'lt-1', label: '< −1', n: 1}, {key: '0-1', label: '0 to 1', n: 1}], n: 2, unknown: 1},
  adherence: [{id: 'stop', label: 'Stop recorded at entry', kept: 2, n: 2, unavailable: 0, min_n: 20},
    {id: 'chase', label: 'Chase limit', kept: 0, n: 0, unavailable: 1, min_n: 20}],
  fixes: [{id: 'LATE_DAY', title: 'Late-day entries', rule: 'intraday entries after 14:45 IST', n_flagged: 12, n_base: 24,
    effect: {expectancy_flagged: -200, expectancy_rest: 300, n_rest: 12}, impact_inr: -6000, trades: []}],
  behaviour: [{id: 'STOP_DISCIPLINE', title: 'Exits past the stop', rule: 'exit worse than the stop', status: 'LOW_SAMPLE', have: 2, need: 10}],
  gave_back: {rows: [{session: '2026-11-05', recorded: true, best: 900, close: 200, given_back: 700}]}};
const SCHEDULE = {session_days: {days: {'2026-11-03': 'OPEN', '2026-11-05': 'OPEN', '2026-11-07': 'WEEKEND', '2026-11-08': 'WEEKEND'},
  special: {'2026-11-08': {name: 'Muhurat'}}}};
const history = (over = {}) => ({period: 'month', setPeriod: () => {}, data: DATA, error: '', at: NOW, retry: () => {}, ...over});
const VIEW = {rev: 'e1', builtAt: '2026-11-06T11:00:00+05:30', parts: {open: {state: 'ok', rows: []}, closed: {state: 'ok', rows: []},
  results: {state: 'ok', row: {trades: 3}, by_type: [], losing: []}}};

describe('Trades history (owner 9 Nov: restored)', () => {
  it('the page has Performance with its period and every restored card', () => {
    expect(historyCards({history: history(), schedule: SCHEDULE, now: NOW}).map(c => c.id)).toEqual(
      ['calendar', 'performance', 'gave-back', 'fix', 'checks', 'day-review', 'charges', 'range']);   // UI spec TH2: one Checks card   // owner 10 Nov: the old view's order; T-3397: + the charges check
    const html = renderWithQuery(<TradesView tab="history" view={VIEW} loading={false} error="" now={NOW} selectedId={null} onSelect={() => {}}
      onSync={() => {}} syncing={false} syncMsg="" canTrack history={history()} schedule={SCHEDULE} />);
    for (const id of ['period-buttons', 'performance', 'calendar', 'bucket-table', 'adherence', 'what-to-fix', 'gave-back-record',
      ]) expect(html).toContain(`data-testid="${id}"`);
    expect(text(html)).toContain('3 trades closed on 2 trading days, 1–6 Nov');   // UI spec TH4: the span in words, never ISO
  });

  it('the period buttons are today / week / month / all and ask the analytics read for that period', () => {
    const t = text(renderWithQuery(<PeriodButtons period="week" onPeriod={() => {}} />));
    expect(t).toBe('Today Week Month All');
    expect(renderWithQuery(<PeriodButtons period="week" onPeriod={() => {}} />)).toMatch(/aria-pressed="true"[^>]*>Week/);
    expect(ANALYTICS_PATH('all')).toBe('/api/trades/analytics?period=all&account=b');   // T-3419: the viewer's account (default B)
    expect(periodPerf(DATA).days.map(d => [d.date, d.net])).toEqual([['2026-11-03', -300], ['2026-11-05', 500]]);
    expect(coverageLine(DATA)).toContain('1 had no stop, so its result in R is not known');   // T-3811: plain words
  });

  it('a day with a trade without a net says so in the daily figures, never a bare dash (review 14 Nov)', () => {
    const data = {...DATA, calendar: [{date: '2026-11-03', net_pnl: null, n_trades: 2, n_unknown: 1}, DATA.calendar[1]]};
    expect(periodPerf(data).days.map(d => d.missing)).toEqual(['Unavailable · 1 trade without net', null]);
    const html = renderWithQuery(<TradesView tab="history" view={VIEW} loading={false} error="" now={NOW} selectedId={null} onSelect={() => {}}
      onSync={() => {}} syncing={false} syncMsg="" canTrack history={history({data})} schedule={SCHEDULE} />);
    const row = text(html.match(/<tr><td data-label="Date">Tue 3 Nov<\/td>[\s\S]*?<\/tr>/)[0]);   // UI spec X9/TH9: the day in words, labelled cells
    expect(row).toContain('Unavailable · 1 trade without net');
    expect(row).not.toMatch(/Tue 3 Nov — /);
  });

  it('draws the calendar (booked day, month total, weekend, special session), R buckets, adherence, fixes and gave back', () => {
    const cal = text(renderWithQuery(<TradingCalendar period={DATA.period} schedule={SCHEDULE} calendar={DATA.booked_calendar} />));
    expect(cal).toContain('booked after charges +₹200.00');
    expect(cal).toContain('SPECIAL');
    expect(renderWithQuery(<TradingCalendar period={DATA.period} schedule={SCHEDULE} calendar={DATA.booked_calendar} />)).toContain('data-kind="weekend"');
    expect(text(renderWithQuery(<RBuckets buckets={DATA.r_buckets} />))).toContain('No stop (trade R unknown) 1');
    const adh = text(renderWithQuery(<Adherence rows={DATA.adherence} />));
    expect(adh).toContain('Stop recorded at entry 2/2 needs n ≥ 20 (have 2)');
    expect(adh).toContain('1 not measurable');
    const fix = text(renderWithQuery(<FixList fixes={DATA.fixes} findings={DATA.behaviour} />));
    expect(fix).toContain('Late-day entries · 12 of 24 trades');
    expect(fix).toContain('impact −₹6,000.00');
    expect(fix).toContain('not enough data (have 2 of 10)');
    expect(text(renderWithQuery(<GaveBack record={DATA.gave_back} />))).toContain('₹700');
  });

  // T-3913: the close says what it adds (the service's split), so it can be checked against the day's closed trades
  it('the gave-back close shows its closed trades and its open positions from entry', () => {
    const record = {rows: [{session: '2026-11-13', best: -107001, close: -180584, given_back: 73583, recorded: true,
      closed_net: 4779, open_from_entry: -185363}], basis: 'b'};
    const t = text(renderWithQuery(<GaveBack record={record} />));
    expect(t).toContain('closed +₹4,779 · open from entry −₹1,85,363');
    const old = text(renderWithQuery(<GaveBack record={{rows: [{...record.rows[0], closed_net: null, open_from_entry: null}]}} />));
    expect(old).not.toContain('open from entry');
  });

  it('your day vs the ideas: yours and the paper ideas side by side', () => {
    const t = text(renderWithQuery(<DayVsIdeasView body={{yours: {trades: 2, wins: 1, losses: 1, net: -150},
      mia: {ideas_alerted: 4, t1_before_stop: 2, stopped: 1, open: 1, net_after_costs: 300}}} />));
    expect(t).toContain('Your trades');
    expect(t).toContain('Paper ideas');
    expect(t).toContain('Ideas alerted 4');
  });

  it('the manual journal checks the fill window from the served schedule', () => {
    const fill = {open: 555, close: 930, openText: '09:15', closeText: '15:30'};
    const form = {entryTime: '09:20', entryPrice: '100', lotSize: '75', exitTime: '', exitPrice: ''};
    expect(formProblem(form, fill)).toBe('');
    expect(formProblem({...form, entryTime: '08:00'}, fill)).toBe('Entry time must be within 09:15-15:30 IST');
    expect(formProblem({...form, exitTime: '09:10', exitPrice: '120'}, fill)).toMatch(/Exit/);
  });

  it('"Track with this plan" is offered for one matching idea and asks for a reason when the checks want one', async () => {
    expect(adoptOffer({hint: {idea_ids: ['I1']}}, 'P1')).toEqual({ideaId: 'I1', positionId: 'P1'});
    expect(adoptOffer({hint: {idea_ids: ['I1', 'I2']}}, 'P1')).toBe(null);
    expect(adoptOffer({link: {idea_id: 'I1'}, hint: {idea_ids: ['I1']}}, 'P1')).toBe(null);
    const out = await runAdopt({ideaId: 'I1', positionId: 'P1'}, '', async () => { throw new Error('x. Adoption needs an override reason (at least 20 characters).'); });
    expect(out.need).toBe(20);
    expect(text(renderWithQuery(<TrackWithPlanForm offer={{ideaId: 'I1', positionId: 'P1'}} onAdopt={async () => ({})} />))).toContain('Track with this plan');
  });
});
