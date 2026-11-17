// T-2771: Tomorrow's watchlist. The Desk card shows only while the service says the list's session has not opened
// ("Tomorrow's watchlist: 12 picks"), unfolding to each pick's reasons, what could trigger and at what level, and that
// trade type's record; the Morning brief carries the same line. T-3098: the words come from the service in short sentences,
// and how the last closed list did on its day is shown per share with a summary. SIMULATED /premarket-plan answers.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import TomorrowWatchlist, {WatchlistResults} from '../components/dashboard/TomorrowWatchlist';
import {briefLine, resultsView, watchlistView} from '../lib/tomorrow-watchlist.js';
import {phaseCardView} from '../components/dashboard/PhaseCard';
import {buildView, dashboardCards} from '../components/dashboard/Dashboard';
import {configContext} from './support/config-context';

const LONG = 'Watch: 139 paper ideas, +0.01 R, but one trading day holds 33 of the 139 ideas (24%; at most 20% allowed)';
const PICK = {symbol: 'TATASTEEL', reasons: ['opened 2.2% higher today'],
  types: [{family: 'INTRADAY_BREAKOUT', side: 'BUY', kind: 'OPTION', level: 152.4, words: 'option buy (CE) on a break above 152.40',
    evidence: {stage: 'WATCH', stage_text: LONG, backtest_text: 'Backtest: 120 modelled trades, not certified', paper_text: 'Paper: 4 ideas'}}],
  plain: {why: 'Opened 2.2% higher. And 1 more.', why_all: 'Opened 2.2% higher. Closed near its day high of 152.40.',
    trigger: 'Call option buy if it goes above 152.40.', also: ['Stock buy on a breakout if it goes above 153.00.'],
    record: 'Past-data test: 120 trades made ₹46 each after costs. On paper: 4 ideas made ₹310 each. Still being tried on paper.'},
  gap_note: 'GIFT NIFTY points to a higher open (+0.4%). The price may already be past this level at the open.'};
const RESULTS = {state: 'READY', note: 'No result yet: this list is for Fri 6 Nov, and that session has not opened.',
  session: '2026-11-05', title: "How Thu 5 Nov's list did", as_of: 'At the close of Thu 5 Nov',
  source: 'Recorded day candles from market data (Kite)', plan_note: 'The list names a level to watch, not a target or a stop.',
  summary: {text: 'Thu 5 Nov list: 1 of 2 worked. 2 reached their level. The average share moved +1.25% on the day.'},
  over_time: {text: 'Last 2 lists: 3 of 6 worked.', rows: [{text: 'Thu 5 Nov: 1 of 2 worked'}, {text: 'Wed 4 Nov: 2 of 4 worked'}]},
  picks: [{symbol: 'INFY', verdict: 'WORKED', verdict_word: 'Worked', verdict_text: 'Went above 102.00 and closed above it.', also: [],
    ideas_text: 'It became 1 idea on paper: 1 reached its target.',
    metrics: [{label: "Day's change", value: '+3.00% from 100.00'}, {label: 'Volume', value: '3.0 times its usual'}]},
  {symbol: 'SBIN', verdict: 'FADED', verdict_word: 'Did not hold', verdict_text: 'Went above 800.00 but closed back below it.',
    also: ['Also watched 810.00: not reached.'], ideas_text: '', metrics: []}]};
const HEADING = "For Fri 6 Nov, from Thu 5 Nov's close: 12 picks";
const UPCOMING = {state: 'UPCOMING', desk_visible: true, label: 'RESEARCH', title: "Tomorrow's watchlist",
  text: "Tomorrow's watchlist: 12 picks", heading: HEADING, picks: [PICK], gap: {line: 'GIFT NIFTY points to an open about +0.4% from the last close.'},
  previous: {text: 'Wed 4 Nov list: 5 of 12 shares became ideas. On paper 2 made money and 1 lost.'},
  results: RESULTS, advisory: 'Picked from closing prices. For research only.'};

describe("Tomorrow's watchlist", () => {
  it('says each pick\'s side first and how stretched it is (T-3183)', () => {
    const pick = {...PICK, symbol: 'PIIND', plain: {...PICK.plain, direction: 'PE, bearish',
      stretch: 'How stretched: 16.8% under EMA 20. RSI 25 on the day, 32 on the last closed week. 1.0% above its 1-year low.'}};
    const html = render(<TomorrowWatchlist block={{...UPCOMING, picks: [pick]}} />);
    expect(html).toContain('<b data-testid="watchlist-direction">PE, bearish</b>');
    expect(html.indexOf('PE, bearish')).toBeLessThan(html.indexOf('Opened 2.2% higher'));
    expect(html).toContain('16.8% under EMA 20');
  });
  it('flags a stretched pick on its own line and keeps it on the list (T-3183)', () => {
    const pick = {symbol: 'M&M', plain: {direction: 'CE, bullish', stretched: 'Stretched: already 10.5% above EMA 20',
      stretch: 'How stretched: 10.5% over EMA 20.'}};
    const html = render(<TomorrowWatchlist block={{...UPCOMING, picks: [pick]}} />);
    expect(html).toContain('M&amp;M');
    expect(html).toContain('<div data-testid="watchlist-stretched"><b>Stretched: already 10.5% above EMA 20</b></div>');
    expect(html).not.toContain('watchlist-left-out');
    expect(render(<TomorrowWatchlist block={{...UPCOMING, picks: [{symbol: 'SBIN', plain: {}}]}} />)).not.toContain('watchlist-stretched');
  });
  it("lists this evening's stream stocks, each with why it is on the list", () => {
    const block = {...UPCOMING, stream_list: {state: 'READY', count: 1, text: 'Stocks on the live stream: 1 chosen this evening',
      names: [{symbol: 'RAIN', why: '0.9% from its upside level 239.10'}]}};
    const html = render(<TomorrowWatchlist block={block} />);
    expect(html).toContain('Stocks on the live stream: 1 chosen this evening');
    expect(html).toContain('<b>RAIN</b>');
    expect(html).toContain('0.9% from its upside level 239.10');
  });
  it('says so when no evening list is written', () => {
    const block = {...UPCOMING, stream_list: {state: 'NONE', count: 0, names: [], text: 'Stocks on the live stream: not written yet'}};
    const html = render(<TomorrowWatchlist block={block} />);
    expect(html).toContain('data-testid="watchlist-stream-text"');
    expect(html).not.toContain('data-testid="watchlist-stream-item"');
  });
  it('shows the count before the open and each pick in short sentences', () => {
    const html = render(<TomorrowWatchlist block={UPCOMING} />);
    expect(html).toContain('data-testid="desk-watchlist"');
    expect(html).toContain('For Fri 6 Nov, from Thu 5 Nov&#x27;s close: 12 picks · RESEARCH');
    expect(html).toContain('<b>TATASTEEL</b>');
    expect(html).toContain('Opened 2.2% higher. And 1 more.');
    expect(html).toContain('Call option buy if it goes above 152.40.');
    expect(html).toContain('Stock buy on a breakout if it goes above 153.00.');
    expect(html).toContain('Past-data test: 120 trades made ₹46 each after costs.');
    expect(html).toContain('GIFT NIFTY points to an open about +0.4%');
    expect(html).toContain('5 of 12 shares became ideas');
  });
  it('never draws the long stage reason or the old evidence lines', () => {
    const html = render(<TomorrowWatchlist block={UPCOMING} />);
    expect(html).not.toContain('one trading day holds');
    expect(html).not.toContain('modelled trades');
    expect(html).not.toContain('Could trigger');
  });
  it('says plainly that the new list has no result yet', () => {
    const html = render(<TomorrowWatchlist block={UPCOMING} />);
    expect(html).toContain('No result yet: this list is for Fri 6 Nov, and that session has not opened.');
    expect(watchlistView({...UPCOMING, results: {state: 'NONE', note: 'No list has run yet.'}}).results).toBeNull();
    const none = render(<TomorrowWatchlist block={{...UPCOMING, results: {state: 'NONE', note: 'No result yet: nothing ran.'}}} />);
    expect(none).toContain('No result yet: nothing ran.');
    expect(none).toContain('5 of 12 shares became ideas');   // the record of the last list still shows
    expect(none).not.toContain('data-testid="watchlist-results"');
  });
  it('shows how the last list did: the summary first, then each share, its data time and source', () => {
    const html = render(<WatchlistResults results={resultsView(RESULTS)} previous="Wed 4 Nov list: 5 of 12 shares became ideas." />);
    expect(html.indexOf('1 of 2 worked')).toBeLessThan(html.indexOf('INFY'));
    expect(html.indexOf('INFY')).toBeLessThan(html.indexOf('SBIN'));
    expect(html).toContain('Last 2 lists: 3 of 6 worked.');
    expect(html).toContain('Wed 4 Nov: 2 of 4 worked');
    expect(html).toContain('data-verdict="WORKED"');
    expect(html).toContain('+3.00% from 100.00');
    expect(html).toContain('3.0 times its usual');
    expect(html).toContain('It became 1 idea on paper: 1 reached its target.');
    expect(html).toContain('Also watched 810.00: not reached.');
    expect(html).toContain('At the close of Thu 5 Nov · Recorded day candles from market data (Kite)');
    expect(html).toContain('not a target or a stop');
  });
  it('draws no results block when the service has none', () => {
    expect(resultsView(undefined)).toBeNull();
    expect(resultsView({state: 'UNAVAILABLE', note: 'x'})).toBeNull();
    expect(watchlistView({...UPCOMING, results: {state: 'UNAVAILABLE', note: 'Results could not be read.'}}).resultNote).toBe('Results could not be read.');
    expect(render(<WatchlistResults results={null} />)).toBe('');
  });
  it('is not in Ideas once the session opened or before any read', () => {
    expect(render(<TomorrowWatchlist block={{...UPCOMING, state: 'PAST', desk_visible: false}} />)).toBe('');
    expect(render(<TomorrowWatchlist block={undefined} />)).toBe('');
    expect(watchlistView({...UPCOMING, state: 'PAST', desk_visible: false}).tone).toBe('mute');
  });
  it('puts the line in the Morning brief before the open only', () => {
    const plan = {morning_brief: {yesterday: {}, watchlist: {state: 'UPCOMING', text: "Tomorrow's watchlist: 12 picks for today"}}};
    expect(briefLine(plan.morning_brief)).toBe("Tomorrow's watchlist: 12 picks for today");   // no count: the served words
    // T-3799 (owner 17 Nov 2026: "Tomorrow's watchlist: 12 picks for today" on the morning it is for): one sentence
    expect(briefLine({watchlist: {state: 'UPCOMING', count: 12, text: "Tomorrow's watchlist: 12 picks for today"}})).toBe("Today's watchlist has 12 shares to watch (research, not ideas).");
    expect(briefLine({watchlist: {state: 'PAST', text: 'x'}})).toBe('');
    const card = phaseCardView({id: 'PREOPEN'}, plan);
    expect(card.title).toBe('Morning brief');
    expect(card.lines).toContain("Tomorrow's watchlist: 12 picks for today");
  });
  it('gives the Dashboard the picks first, then a card of how the last list did', () => {
    const failed = {data: null, error: 'x', refetch: () => {}};
    const universe = {name: 'NIFTY 50', items: [], status: 'UNAVAILABLE', error: 'x', refetch: () => {}};
    const ui = {selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev'};
    const now = Date.parse('2026-11-05T18:00:00+05:30');
    const view = buildView({config: configContext(), now, insight: failed, universe, catalogue: {rows: []}, monitor: failed, plan: failed, news: {}, ui});
    const cardsOf = block => dashboardCards({view: {...view, plan: {tomorrow_watchlist: block}, readFailures: {}}, ui,
      set: {selected: () => {}, research: () => {}}, universe, now});
    const cards = cardsOf(UPCOMING);
    const ids = cards.map(c => c.id);
    expect(ids.indexOf('watchlist')).toBeLessThan(ids.indexOf('watchlist-results'));
    const card = cards.find(c => c.id === 'watchlist');
    expect(card.title).toBe(HEADING);                      // owner 7 Nov: the title says the session and the close
    const list = render(card.body);
    expect(list).toContain('<b>TATASTEEL</b>');
    expect(list).not.toContain('No result yet');           // about results: it sits with them
    expect(list).not.toContain('1 of 2 worked');
    const done = cards.find(c => c.id === 'watchlist-results');
    expect(done.title).toBe("How Thu 5 Nov's list did");
    expect(render(done.body)).toContain('1 of 2 worked');
    // T-3799 (owner 17 Nov 2026): the next list's "No result yet" note contradicted the last list's result: not drawn with it
    expect(render(done.body)).not.toContain('No result yet');
    const none = cardsOf({...UPCOMING, results: {state: 'NONE', note: 'No result yet: nothing ran.'}});
    // owner 12 Nov 2026: the results card stays on the page and says why there is no result yet, with the last list's line
    const empty = render(none.find(c => c.id === 'watchlist-results').body);
    expect(empty).toContain('No result yet: nothing ran.');
    expect(empty).toContain('5 of 12 shares became ideas');
  });
  it('says on the folded Desk line which session the list is for, names the picks, and how to open it', () => {
    const html = render(<TomorrowWatchlist block={UPCOMING} />);
    const fold = html.slice(html.indexOf('<summary'), html.indexOf('</summary>'));
    expect(fold).toContain('For Fri 6 Nov, from Thu 5 Nov&#x27;s close: 12 picks');
    expect(fold).toContain('TATASTEEL');
    expect(fold).toContain('click to open');
    expect(fold).toContain('How Thu 5 Nov&#x27;s list did');
    expect(fold).not.toContain('INFY');                    // the last list's shares are not in this line
  });
  it('draws the picks before the results, and the results under a heading naming the session they judged', () => {
    const html = render(<TomorrowWatchlist block={UPCOMING} />);
    const body = html.slice(html.indexOf('</summary>'));
    expect(body.indexOf('<b>TATASTEEL</b>')).toBeLessThan(body.indexOf('data-testid="watchlist-results-title"'));
    expect(body).toContain('data-testid="watchlist-results-title">How Thu 5 Nov&#x27;s list did</h4>');
    expect(body.indexOf('data-testid="watchlist-results-title"')).toBeLessThan(body.indexOf('No result yet'));
    expect(body.indexOf('data-testid="watchlist-results-title"')).toBeLessThan(body.indexOf('INFY'));
  });
  it('says how to open every folded list inside it', () => {
    const block = {...UPCOMING, stream_list: {state: 'READY', count: 1, text: 'Stocks on the live stream: 1 chosen this evening', names: [{symbol: 'RAIN', why: 'near'}]}};
    const html = render(<TomorrowWatchlist block={block} />);
    expect(html).toContain('Stocks on the live stream: 1 chosen this evening · click to open');
    expect(html).toContain('Last 2 lists: 3 of 6 worked. · click to open');
  });
  it('never shows an internal code on the card', () => {
    const v = watchlistView(UPCOMING);
    const words = [v.text, v.resultNote, ...v.items.flatMap(i => [i.why, i.trigger, i.record]),
      v.results.summary, ...v.results.picks.flatMap(r => [r.word, r.text])].join(' ');
    expect(words).not.toMatch(/[A-Z]+_[A-Z]+/);
  });
});
