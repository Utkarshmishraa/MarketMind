// T-2771: Tomorrow's watchlist. The Desk card shows only while the service says the list's session has not opened
// ("Tomorrow's watchlist: 12 picks"), unfolding to each pick's reasons, the idea type that could trigger and its level,
// and that type's evidence; the Morning brief carries the same line. SIMULATED /premarket-plan answers.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import TomorrowWatchlist from '../components/desk/TomorrowWatchlist';
import {briefLine, watchlistView} from '../lib/ui-core/tomorrow-watchlist.js';
import {phaseCardView} from '../components/dashboard/PhaseCard';

const PICK = {symbol: 'TATASTEEL', reasons: ['opened 2.2% higher today', "closed near the day's high 152.40 (tomorrow's previous-day level)"],
  types: [{family: 'INTRADAY_BREAKOUT', side: 'BUY', kind: 'OPTION', level: 152.4, words: 'option buy (CE) on a break above 152.40',
    evidence: {stage_text: 'Paper testing: 4 of 30 ideas, Rs 310 avg', backtest_text: 'Backtest: 120 modelled trades, Rs 46 per trade after costs, not certified',
      paper_text: 'Paper: 4 ideas, Rs 310 avg'}},
  {family: 'BREAKOUT', side: 'BUY', kind: 'EQUITY', level: 153, words: 'stock buy (trend breakout) above 153.00'}],
  gap_note: 'GIFT NIFTY points to a higher open (+0.42%): the level may be reached at the open'};
const UPCOMING = {state: 'UPCOMING', desk_visible: true, label: 'RESEARCH', title: "Tomorrow's watchlist",
  text: "Tomorrow's watchlist: 12 picks", picks: [PICK], gap: {line: 'GIFT NIFTY implies +0.42% at the open'},
  previous: {text: 'Last watchlist (Wed 04 Nov): 5 of 12 picks became ideas; 2 ended in profit, 1 in a loss'},
  advisory: 'Research list from closing prices: advisory only.'};

describe("Tomorrow's watchlist", () => {
  it('shows the count before the open and each pick with why, the trigger level and its evidence', () => {
    const html = render(<TomorrowWatchlist block={UPCOMING} />);
    expect(html).toContain('data-testid="desk-watchlist"');
    expect(html).toContain("Tomorrow&#x27;s watchlist: 12 picks · RESEARCH");
    expect(html).toContain('TATASTEEL</b> · opened 2.2% higher today');
    expect(html).toContain('Could trigger: option buy (CE) on a break above 152.40 (also stock buy (trend breakout) above 153.00)');
    expect(html).toContain('Paper testing: 4 of 30 ideas, Rs 310 avg · Backtest: 120 modelled trades');
    expect(html).toContain('GIFT NIFTY implies +0.42% at the open');
    expect(html).toContain('5 of 12 picks became ideas');
  });
  it('is not on the Desk once the session opened or before any read', () => {
    expect(render(<TomorrowWatchlist block={{...UPCOMING, state: 'PAST', desk_visible: false}} />)).toBe('');
    expect(render(<TomorrowWatchlist block={undefined} />)).toBe('');
    expect(watchlistView({...UPCOMING, state: 'PAST', desk_visible: false}).tone).toBe('mute');
  });
  it('puts the line in the Morning brief before the open only', () => {
    const plan = {morning_brief: {yesterday: {}, watchlist: {state: 'UPCOMING', text: "Tomorrow's watchlist: 12 picks for today"}}};
    expect(briefLine(plan.morning_brief)).toBe("Tomorrow's watchlist: 12 picks for today");
    expect(briefLine({watchlist: {state: 'PAST', text: 'x'}})).toBe('');
    const card = phaseCardView({id: 'PREOPEN'}, plan);
    expect(card.title).toBe('Morning brief');
    expect(card.lines).toContain("Tomorrow's watchlist: 12 picks for today");
  });
  it('never shows an internal code on the card', () => {
    const v = watchlistView(UPCOMING);
    expect([v.text, ...v.items.flatMap(i => [i.why, i.trigger, i.stage, i.evidence])].join(' ')).not.toMatch(/[A-Z]+_[A-Z]+/);
  });
});
