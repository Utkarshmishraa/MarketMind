// Owner 16 Nov 2026 ("make the UI more meaningful"; proper cards for the new experimental kinds): every act-now card
// leads with the decision facts in one glance (what to do, entry, stop, target, risk for one lot, time left, why now),
// then details that never repeat them; a Strategy idea shows its legs, max profit, max loss, margin and certification;
// paper and experimental rows are muted and never in Act now; a hedge, an option sell and the holding review each have
// their own card; Research › Paper lists the experimental ideas on paper and the lane's paper rows with their label.
// Fails on the old code: the act-now card led with the generic fact list, experimental rows were drawn generically and
// the Paper page had neither table. SIMULATED rows; fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/components/desk/TakeThis', () => ({default: () => null}));
vi.mock('@/components/ui/Drawer', async (orig) => ({...(await orig()), useDrawer: () => ({open: () => {}})}));

import {decisionFacts, deskSections, isMeasuredOnly, timeLeft, toneOf} from '../components/desk/desk-view-model.js';
import {experimentalCard, tradeTitle} from '../components/desk/kinds.js';
import {caseCards} from '../components/desk/DeskView.jsx';
import {paperIdeaRows, LANE_PAPER_LINE} from '../components/paper-ledger/paper-ideas.js';
import {paperIdeaCards} from '../components/paper-ledger/PaperIdeas.jsx';

const NOW = Date.parse('2026-11-16T05:00:00Z');   // 10:30 IST
const ready = {key: 'idea:O1', band: 'act', kind: 'idea', group: 'index_option', status: 'Ready', label: 'Buy NIFTY 25300 CE',
  numbers: [{name: 'Entry', value: '120.50'}, {name: 'Stop', value: '101.25'}, {name: 'T1', value: '140.00'}, {name: 'R:R', value: '1.0'}],
  why: 'all checks pass · Inside the entry window', decision: {risk: 'Risk 1 lot: ₹1,444', until: '2026-11-16T11:12:00+05:30'},
  facts: [{name: 'Entry', value: '120.50'}, {name: 'Expiry', value: '25 Nov'}]};
const strategy = {key: 'alert:SA1', band: 'act', kind: 'strategy', group: 'strategy', status: 'Certified, takeable', takeable: true,
  label: 'Strategy idea · NIFTY iron condor', legs: ['Sell 23500 PE', 'Buy 23300 PE'], certification: 'Certified and approved by you: takeable',
  facts: [{name: 'You receive', value: '₹4,500'}, {name: 'Max profit', value: '₹4,500'}, {name: 'Max loss', value: '₹10,500'},
    {name: 'Margin', value: '₹41,000'}, {name: 'Certification', value: 'Certified and approved by you: takeable'}]};
const sell = {key: 'exp:sells:NIFTY:X', band: 'watch', kind: 'strategy', experimental: true, producer: 'sells', template: 'X',
  label: 'Sell NIFTY 24000 PE', status: 'Experimental', lines: ['Quotes are live'],
  facts: [{name: 'Credit', value: '₹3,000 for 1 lot of 75'}, {name: 'Margin', value: '₹1,10,000 (Kite margin calculation)'},
    {name: 'Return on margin', value: '2.7% if the whole credit is kept'}, {name: 'Take profit', value: 'buy back at 20.00'},
    {name: 'Stop', value: 'buy back at 80.00'}, {name: 'Time exit', value: '25 Nov 15:00'}, {name: 'Risk', value: 'Loss is not limited: a naked short option'},
    {name: 'Defined risk', value: 'Sell 24000 PE, buy 23800 PE: most it can lose ₹12,000'}, {name: 'Delta', value: '0.18'}]};
const hedge = {key: 'exp:hedges:RELIANCE:protective_put', band: 'watch', kind: 'strategy', experimental: true, producer: 'hedges',
  template: 'protective_put', label: 'Protective put · RELIANCE', status: 'Experimental',
  lines: ['you hold 40, one lot covers 500: this over-hedges', 'Settles by delivery'],
  facts: [{name: 'You pay', value: '₹6,200'}, {name: 'Protection', value: 'below 1,300.00 (5.0% under)'}, {name: 'Upside cap', value: 'none: the upside stays'},
    {name: 'Break-even', value: '1,412.40'}, {name: 'Margin', value: 'premium only: a bought option needs no margin'}, {name: 'Expiry', value: '25 Nov 2026'}]};
const review = {key: 'review::TCS', band: 'info', kind: 'review', label: 'Your holding · TCS', status: 'Hold, review again Friday',
  numbers: [{name: 'Stop', value: '3,800'}, {name: 'Target', value: '4,300'}], lines: ['Horizon: 2 weeks']};
const paperLane = {key: 'idea:P1', band: 'act', kind: 'idea', status: 'Paper', label: 'Buy NIFTY 25500 CE', numbers: [{name: 'Entry', value: '88.00'}]};

describe('an act-now card leads with the decision, once', () => {
  it('what to do, entry, stop, target, risk for 1 lot, time left and why now', () => {
    expect(decisionFacts(ready, NOW).map(f => [f.label, f.value])).toEqual([['What to do', 'Buy NIFTY 25300 CE'], ['Entry', '120.50'],
      ['Stop', '101.25'], ['Target', '140.00'], ['Risk for 1 lot', '₹1,444'], ['Time left', 'until 11:12 · 42 min left'], ['Why now', 'all checks pass · Inside the entry window']]);
    expect(timeLeft('2026-11-16T10:00:00+05:30', NOW)).toBe('entry window closed');
    expect(decisionFacts({...ready, band: 'watch'}, NOW)).toEqual([]);
  });
  it('the glance leads the card and the details below never repeat it', () => {
    const html = renderToStaticMarkup(<>{caseCards(ready, {now: NOW})[0].body}</>);
    expect(html.indexOf('data-testid="desk-decision"')).toBeLessThan(html.indexOf('data-testid="desk-facts"'));
    expect(html.match(/120\.50/g)).toHaveLength(1);
    expect(html).toContain('Expiry');
  });
  it('a Strategy idea shows its legs, max profit, max loss, margin and certification', () => {
    expect(decisionFacts(strategy, NOW).map(f => f.label)).toEqual(['What to do', 'Legs', 'Max profit', 'Max loss', 'Margin', 'Certification']);
    const cards = caseCards(strategy, {now: NOW});
    expect(cards.map(c => c.id)).not.toContain('row-legs');   // the legs are in the glance, not a second card
  });
});

describe('paper and experimental rows are measured, muted and never in Act now', () => {
  it('moved to Watch and muted', () => {
    const [act, watch] = deskSections({rows: [ready, paperLane, {...sell, band: 'act'}]});
    expect(act.rows.map(r => r.key)).toEqual(['idea:O1']);
    expect(watch.rows.map(r => r.key)).toEqual(['idea:P1', 'exp:sells:NIFTY:X']);
    expect(isMeasuredOnly(paperLane) && isMeasuredOnly(sell) && !isMeasuredOnly(ready)).toBe(true);
    expect(toneOf('Paper')).toBe('mute');
    expect(renderToStaticMarkup(<>{caseCards(paperLane, {now: NOW})[0].body}</>)).toContain(LANE_PAPER_LINE);
  });
});

describe('proper cards for the experimental kinds', () => {
  it('an option sell: credit, margin, return on margin, the exits, Loss is not limited with the defined-risk spread beside it', () => {
    const c = experimentalCard(sell);
    expect(c.title).toBe('The option sell');
    expect(c.lead.map(f => f.name)).toEqual(['Credit', 'Margin', 'Return on margin', 'Take profit', 'Stop', 'Time exit']);
    expect(c.warn).toBe('Loss is not limited: a naked short option');
    expect(c.beside).toMatch(/^Sell 24000 PE, buy 23800 PE/);
    expect(c.rest.map(f => f.name)).toEqual(['Delta']);
    const html = renderToStaticMarkup(<>{caseCards(sell, {now: NOW})[0].body}</>);
    expect(html).toContain('data-testid="desk-exp-risk"');
    expect(html).toContain('Defined risk instead: Sell 24000 PE');
  });
  it('a hedge: cost, protection, upside cap, break-even, margin and the over-hedge line; its own title', () => {
    const c = experimentalCard(hedge);
    expect(c.title).toBe('Protective put');
    expect(c.lead.map(f => f.name)).toEqual(['You pay', 'Protection', 'Upside cap', 'Break-even', 'Margin']);
    expect(c.warn).toBe('you hold 40, one lot covers 500: this over-hedges');
    expect(c.lines).toEqual(['Settles by delivery']);
    expect(tradeTitle({...hedge, template: 'index_put'})).toBe('NIFTY portfolio hedge');
  });
  it('the holding review: what it says, its stop and target, research not advice', () => {
    const c = experimentalCard(review);
    expect(c.title).toBe('Your holding review');
    expect(c.lead.map(f => [f.name, f.value])).toEqual([['What the review says', 'Hold, review again Friday'], ['Stop', '3,800'], ['Target', '4,300']]);
    expect(c.lines.at(-1)).toMatch(/^Research, not advice/);
  });
});

describe('Research › Paper: the experimental table and the lane paper rows', () => {
  it('labelled rows from the Ideas view', () => {
    const body = {rows: [ready, {...sell, paper: {state: 'closed', pnl: 840, reason: 'profit target'}}, {...hedge, paper: null}, paperLane]};
    const v = paperIdeaRows(body);
    expect(v.experimental.map(r => [r.kind, r.state])).toEqual([['Option sell', 'Closed: profit target'], ['Hedge for your holdings', 'Not on paper yet']]);
    expect(v.experimental[0].pnl).toMatch(/840/);
    expect(v.lane).toEqual([{key: 'idea:P1', label: 'Buy NIFTY 25500 CE', status: LANE_PAPER_LINE, numbers: 'Entry 88.00'}]);
    const cards = paperIdeaCards(body);
    const html = renderToStaticMarkup(<>{cards.map(c => <div key={c.id}>{c.body}</div>)}</>);
    expect(html).toContain('title="Paper: this rule is being measured before it alerts"');
    expect(cards[1].help).toBe('Paper: this rule is being measured before it alerts.');
    expect(paperIdeaCards(null, {failed: 'HTTP 503'})[0]).toMatchObject({state: 'na'});
  });
  it('T-4055: the Levels column is drawn only when a lane paper row has a level to show', () => {
    const lane = body => renderToStaticMarkup(paperIdeaCards(body)[1].body);
    expect(lane({rows: [paperLane]})).toContain('Levels');
    expect(lane({rows: [{...paperLane, numbers: []}]})).not.toContain('Levels');   // old: a column of dashes
    expect(lane({rows: [{...paperLane, numbers: []}]})).toContain('Buy NIFTY 25500 CE');
  });
});
