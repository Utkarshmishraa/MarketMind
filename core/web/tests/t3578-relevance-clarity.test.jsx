// T-3578 (14 Nov 2026 app review, relevance and clarity): Holdings names its largest holding and largest loss beside
// Needs a look and how many sectors are known; the Dashboard's news count says what it counts (open trades and Desk
// ideas apart) and its breadth adds up (up / down / the rest); a chart with no position linked says so and lists the open
// legs on the same underlying; the Desk's segment count says what it counts and waiting rows that share a reason are
// grouped. Fails on the old code: none of these functions or words existed. SIMULATED rows, fixed clock, no browser.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {buildHoldingsView} from '../components/portfolio/holdings-view.js';
import {holdingsFactsLines, holdingsViewCards, sectorCoverageText} from '../components/portfolio/holdings-cards.jsx';
import {breadthRestWords, dashboardKpis, newsView} from '../components/dashboard/template.js';
import {breadthView} from '../lib/market-day.js';
import {chartUnderlying, positionsOnUnderlying} from '../components/chart/rail-model.js';
import {TradeCard} from '../components/chart/ChartCards.jsx';
import {groupByReason, waitReason} from '../components/desk/desk-view-model.js';
import DeskRows from '../components/desk/DeskRows.jsx';

vi.useFakeTimers();
vi.setSystemTime(new Date('2026-11-13T11:00:00+05:30'));

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const TICKET = /\b(T|R|D|KT)-\d{2,4}\b/;

const HOLD = [
  {symbol: 'AAA', quantity: 10, ltp: 100, pnl: -200, dayChangePct: -2.5, sector: 'Unknown'},   // 1000, loss 200
  {symbol: 'BBB', quantity: 30, ltp: 100, pnl: 400, dayChangePct: 1, sector: 'Banks'},         // 3000, largest
  {symbol: 'CCC', quantity: 10, ltp: 100, pnl: -500, dayChangePct: 0.5, sector: 'Banks'},      // 1000, loss 500
];

describe('Holdings: largest holding and largest loss as facts, sector coverage', () => {
  it('names the largest share of the holdings value and the largest loss since bought', () => {
    const view = buildHoldingsView({rows: HOLD});
    expect(view.largestLoss).toMatchObject({symbol: 'CCC', pnl: -500});
    const lines = holdingsFactsLines(view, {showRupees: true}).map(l => l.text);
    expect(lines[0]).toBe('Largest holding: BBB · 60.0% of your holdings value');
    expect(lines[1]).toMatch(/^Largest loss since bought: CCC · −₹500/);
    // rupees hidden on a viewer host: the percent from cost instead
    expect(holdingsFactsLines(view, {showRupees: false})[1].text).toBe('Largest loss since bought: CCC · down 33.3% from cost');
    const none = buildHoldingsView({rows: [HOLD[1]]});
    expect(holdingsFactsLines(none).map(l => l.text)).toContain('No holding is below your buy price');
  });

  // UI spec HO5 (16 Nov): the largest holding and loss lines lead the Concentration card (no card of their own)
  it('the facts lead the concentration card; sector known for X of N on it', () => {
    const view = buildHoldingsView({rows: HOLD});
    expect(sectorCoverageText(view)).toBe('Sector known for 2 of 3 holdings');
    const cards = holdingsViewCards(view, {showRupees: true});
    expect(cards.map(c => c.id)).not.toContain('hold-facts');
    const conc = renderToStaticMarkup(<>{cards.find(c => c.id === 'concentration').body}</>);
    expect(text(conc)).toContain('Sector known for 2 of 3 holdings');
    expect(conc).toContain('data-testid="holdings-facts"');
    const facts = text(conc);
    expect(facts).not.toMatch(/sell|reduce|should|trim/i);   // facts, never advice
  });
});

describe('Dashboard: the news count says what it counts; breadth adds up', () => {
  const news = {data: {fetchedAt: '2026-11-13T10:50:00+05:30', items: [
    {id: 1, title: 'x', tickers: ['RELIANCE']}, {id: 2, title: 'y', tickers: ['TCS']}, {id: 3, title: 'z', tickers: ['ITC']}]}, error: ''};
  const monitor = {active: [{tradingsymbol: 'RELIANCE26NOVFUT'}], queue: {items: [{symbol: 'TCS'}, {symbol: 'INFY'}]}};

  it('open trades and trade ideas are counted apart, and holdings are named as not counted', () => {
    const v = newsView(news, monitor);
    expect(v).toMatchObject({count: 2, onTrades: 1, onIdeas: 1});
    const kpi = dashboardKpis({news: v}).find(k => k.id === 'news');
    expect(kpi.change).toBe('RELIANCE, TCS · 1 on open trades, 1 on trade ideas');
    expect(kpi.source).toMatch(/not your holdings/);
    expect(kpi.help).toMatch(/held stocks are counted on Trades › Holdings/);
  });

  it('up + down + the rest add to the total; "unchanged" only when the feed sends it', () => {
    const plain = breadthView({data: {breadth: {advances: 30, declines: 15, constituents_quoted: 50}}});
    expect(plain.advances + plain.declines + plain.rest).toBe(50);
    expect(breadthRestWords(plain)).toBe('5 unchanged or unread · of 50');
    const fed = breadthView({data: {breadth: {advances: 30, declines: 15, unchanged: 3, constituents_quoted: 50}}});
    expect(breadthRestWords(fed)).toBe('3 unchanged, 2 unread · of 50');
    const all = breadthView({data: {breadth: {advances: 30, declines: 17, unchanged: 3, constituents_quoted: 50}}});
    expect(breadthRestWords(all)).toBe('3 unchanged · of 50');
    expect(dashboardKpis({breadth: plain, news: {}}).find(k => k.id === 'stocks').change).toBe('5 unchanged or unread · of 50');
  });
});

describe('Charts: no position linked to this chart', () => {
  const LEGS = [
    {id: 'P1', tradingsymbol: 'NIFTY26N1725600CE', underlying: 'NIFTY', kind: 'OPTION', side: 'BUY', quantity: 75, status: 'OPEN', opened_at: '2026-11-13T09:31:00+05:30'},
    {id: 'P2', tradingsymbol: 'NIFTY26N1725000PE', underlying: 'NIFTY', kind: 'OPTION', side: 'SELL', quantity: 75, status: 'CLOSED', opened_at: '2026-11-13T09:40:00+05:30'},
    {id: 'P3', tradingsymbol: 'RELIANCE', kind: 'EQUITY', side: 'BUY', quantity: 5, status: 'OPEN', opened_at: '2026-11-13T10:00:00+05:30'},
  ];

  it('finds the open legs on the chart\'s underlying, for an index and for a contract chart', () => {
    expect(positionsOnUnderlying({chartSymbol: 'NIFTY'}, LEGS).map(r => r.id)).toEqual(['P1']);
    expect(chartUnderlying({chartSymbol: 'NIFTY26N1825700CE', exchange: 'NFO'})).toBe('NIFTY');
    expect(positionsOnUnderlying({chartSymbol: 'NIFTY26N1825700CE', exchange: 'NFO'}, LEGS).map(r => r.id)).toEqual(['P1']);
    expect(positionsOnUnderlying({chartSymbol: 'RELIANCE'}, LEGS).map(r => r.id)).toEqual(['P3']);
    expect(positionsOnUnderlying({chartSymbol: 'TCS'}, LEGS)).toEqual([]);
  });

  it('says so and a click opens that contract\'s chart through the menu\'s own select', () => {
    const rows = positionsOnUnderlying({chartSymbol: 'NIFTY'}, LEGS);
    const html = renderToStaticMarkup(<TradeCard trade={null} samePositions={rows} onSelect={() => {}} />);
    expect(text(html)).toContain('No position linked to this chart');
    expect(html).toContain('data-key="trade:P1"');
    expect(text(renderToStaticMarkup(<TradeCard trade={null} samePositions={[]} />))).toContain('No open position on the same underlying');
    // T-4056: before the positions answer the card keeps its place and says it is reading them (it was drawn late)
    expect(renderToStaticMarkup(<TradeCard trade={null} samePositions={null} />)).toContain('Reading your positions');
    expect(text(renderToStaticMarkup(<TradeCard trade={null} samePositions={null} positionsProblem="timeout" />))).toContain('Your positions could not be read (timeout)');
    const picked = [];
    const el = TradeCard({trade: null, samePositions: rows, onSelect: r => picked.push(r)});
    const button = findButton(el);
    button.props.onClick();
    expect(picked[0]).toMatchObject({kind: 'trade', id: 'P1'});
  });
});

function findButton(node) {
  if (!node || typeof node !== 'object') return null;
  if (typeof node.type === 'function') return findButton(node.type(node.props));
  if (node.type === 'button') return node;
  const kids = [].concat(node.props?.children ?? []);
  for (const k of kids.flat(Infinity)) { const b = findButton(k); if (b) return b; }
  return null;
}

describe('Desk: waiting rows grouped by reason', () => {
  it('rows sharing a reason group under it (two or more); each row stays whole; Act now never groups', () => {
    const WAIT = 'Waits for Mon 16 Nov open';
    const rows = [
      {key: 'p1', band: 'watch', group: 'pick', label: 'SBIN', status: WAIT, why: 'CE above 900'},
      {key: 'l1', band: 'watch', group: 'index_level', label: 'NIFTY', status: 'Watch', why: 'Fires past the last session high or low.'},
      {key: 'p2', band: 'watch', group: 'pick', label: 'PNB', status: WAIT, why: 'PE below 100'},
      {key: 'l2', band: 'watch', group: 'index_level', label: 'BANKNIFTY', status: 'Watch', why: 'Fires past the last session high or low.'},
      {key: 'x', band: 'watch', group: 'stock', label: 'Buy ITC', status: 'Watch', why: 'Volume low'},
    ];
    expect(waitReason({band: 'act', status: WAIT})).toBeNull();
    const groups = groupByReason(rows);
    expect(groups.map(g => [g.reason, g.rows.map(r => r.key)])).toEqual([
      [WAIT, ['p1', 'p2']], ['Fires past the last session high or low.', ['l1', 'l2']], [null, ['x']]]);
    const html = renderToStaticMarkup(<DeskRows sections={[{id: 'watch', title: 'Watch', open: true, rows}]} now={Date.now()} selected={null} onSelect={() => {}} />);
    expect(html.match(/data-testid="desk-reason-group"/g)).toHaveLength(2);
    expect(html.match(/data-testid="desk-row"/g)).toHaveLength(5);
    expect(text(html)).toContain('2 wait for Mon 16 Nov open');   // T-3812: said once, not "2 waiting · Waits for ..."
    expect(text(html)).toContain('2 · Fires past the last session high or low.');
    expect(text(html)).not.toMatch(TICKET);
  });
});
