// T-4056 (owner 17 Nov 2026: "on home select each indices tab and check how ui flickers because cards show and hide.
// same issue across other pages and sometime data for particular index is not loading when clicked -- verify across"):
// on every page with a choice the same cards stay in the same order for every choice, the last answer stays on screen
// marked Updating while the new one is read (lib/held-choice.ts, components/ui/Updating), and a choice with nothing
// says so in one line inside its card. Behaviour on SIMULATED rows with a fixed clock; never pixels.
// Fails on the old code: Home drew 5 / 4 / 1 index cards by chip (an index with no company list: the day card alone;
// one sector: no Sectors card); a switch after an index with no list showed LOADING (the empty answer was held); a
// failed company read waited a whole poll period; the Trades view emptied on an account change; the Charts trade and
// mood cards were drawn late or not at all; an Ideas choice with no idea emptied the case column and an idea's case
// cards came and went by kind.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryObserver} from '@tanstack/react-query';
import {heldChoice} from '../lib/held-choice';
import {UPDATING_WORD, markUpdating} from '../components/ui/Updating';
import {buildView, indexBlockCards, IndexBlock} from '../components/dashboard/Dashboard.jsx';
import {universeShown, universeWaiting} from '../components/dashboard/useDashboardData.js';
import {heatProvider} from '../components/dashboard/home-index.js';
import {INDEX_LIST, INDEX_ROOTS} from '../lib/indices.js';
import {tradesViewQuery} from '../hooks/useTradesView';
import {TradeCard} from '../components/chart/ChartCards.jsx';
import ChartMoodCard, {NO_MOOD} from '../components/mood/ChartMoodCard.jsx';
import {caseCards, CASE_IDS, noIdeaCards, NO_IDEA} from '../components/desk/DeskView.jsx';
import {configContext} from './support/config-context.js';

const D = '2026-10-08';
const NOW = Date.parse(`${D}T11:42:07+05:30`);
const config = configContext();
const noop = () => {};
const set = {index: noop, heatMode: noop, moversBasis: noop, research: noop, focus: noop};
const html = node => renderToStaticMarkup(<>{node}</>);
const item = (symbol, pct, sector) => ({symbol, companyName: symbol, sector, currentPrice: 100, dayChangePct: pct, quoteStatus: 'VALID',
  quoteTimestamp: `${D}T11:41:00+05:30`});
const row = (symbol, last) => ({symbol, name: symbol, last, change: 10, percent_change: 0.4, open: last - 5, high: last + 20, low: last - 30,
  previous_close: last - 10, timestamp: `${D}T11:42:07+05:30`});
const insight = {error: '', data: {orchestrator: {status: 'VALID', observed_at: `${D}T11:42:07+05:30`},
  indices: INDEX_ROOTS.map((s, i) => row(s, 1000 + i * 100)), breadth: {advances: 36, declines: 14, ratio: 2.57, constituents_quoted: 50}}};
const LISTED = new Set(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'NIFTYNXT50']);
const catalogue = {rows: [{provider_symbol: heatProvider('ALL'), has_members: true},
  ...INDEX_LIST.map(i => ({provider_symbol: heatProvider(i.symbol), has_members: LISTED.has(i.symbol)}))]};
const answerFor = index => {
  const name = heatProvider(index).replace(/^NSE:/, '');
  if (!LISTED.has(index) && index !== 'ALL') return {name, status: 'UNSUPPORTED', error: 'No verified company list for this index yet.', items: []};
  const one = index === 'BANKNIFTY' || index === 'FINNIFTY';
  return {name, status: 'OK', error: '', items: [item('AAA', 1.2, 'Financial Services'), item('BBB', -0.4, one ? 'Financial Services' : 'Information Technology'),
    item('CCC', 0.3, one ? 'Financial Services' : 'Capital Goods')]};
};
const cardsOf = (index, universe = answerFor(index)) => {
  const ui = {index, selected: heatProvider(index), heatMode: 'sector', moversBasis: 'prev', research: ''};
  const view = buildView({config, now: NOW, insight, universe, catalogue, monitor: {data: {events: []}, error: ''},
    plan: {data: {calendar: {events_today: []}}, error: ''}, news: {data: {items: []}, error: ''}, ui});
  return indexBlockCards({view, ui, set, universe, now: NOW});
};

describe('the shared rule: the last answer stays, marked, until the new choice answers', () => {
  it('heldChoice draws the held choice while the picked one reads, then the picked one; a non-keepable answer is drawn, not held', () => {
    const a = heldChoice(null, 'A', {v: 1}, true);
    expect(a).toMatchObject({choice: 'A', updating: null});
    const reading = heldChoice(a.keep, 'B', null, false);
    expect(reading).toMatchObject({choice: 'A', value: {v: 1}, updating: 'B'});
    const empty = heldChoice(reading.keep, 'B', {v: 0}, true, false);
    expect(empty).toMatchObject({choice: 'B', value: {v: 0}, updating: null});
    expect(empty.keep).toEqual({choice: 'A', value: {v: 1}});   // the next switch still has A to show
  });
  it('the Updating mark goes before a card\'s own chip, and only while updating', () => {
    const card = {id: 'x', title: 'X', chip: <span>own</span>};
    expect(markUpdating(card, false)).toBe(card);
    const marked = html(markUpdating(card, 'Reading B', 'Reading B').chip);
    expect(marked).toMatch(new RegExp(`data-updating=""[^>]*>${UPDATING_WORD}</span><span>own`));
  });
});

describe('Home: every index chip with a company list draws the same cards in the same order', () => {
  const ids = cards => cards.map(c => c.id);
  const reference = ids(cardsOf('NIFTY'));
  for (const index of ['ALL', ...INDEX_ROOTS]) {
    it(`${index}: the cards of NIFTY 50, in its order; without a company list the map's card says so once`, () => {
      const cards = cardsOf(index);
      const listed = index === 'ALL' || LISTED.has(index);
      if (listed) {
        expect(ids(cards)).toEqual(reference);
        for (const c of cards.filter(c => ['moves', 'sectors', 'heat'].includes(c.id))) expect(c.state, c.id).not.toBe('na');
        return;
      }
      // T-4162 (live 19 Nov 2026: three near-empty cards with the same line): the day card and Events keep their places,
      // the map's card says the list is missing, once; no Biggest moves or Sectors card
      // T-4056 (reopened live 19 Nov: 11 / 9 cards by chip): the same cards in the same order, Biggest moves and Sectors
      // keep their places with a short line; the map's card says the list is missing, once
      expect(ids(cards)).toEqual(reference);
      const said = cards.filter(c => c.state === 'na');
      expect(said.map(c => c.id)).toEqual(['moves', 'sectors', 'heat']);
      expect(said.find(c => c.id === 'heat').reason).toMatch(new RegExp(`^${INDEX_LIST.find(i => i.symbol === index).label} has no company list recorded yet`));
    });
  }
  it('an index of one sector names its sector in one line', () => {
    const sectors = cardsOf('BANKNIFTY').find(c => c.id === 'sectors');
    expect(html(sectors.body)).toContain('company is in one sector: ');
  });
});

describe('Home: a switch keeps the last company list on screen, named and marked Updating', () => {
  const nifty = heatProvider('NIFTY'), bank = heatProvider('BANKNIFTY'), sensex = heatProvider('SENSEX');
  const first = heldChoice(null, nifty, answerFor('NIFTY'), true, true);
  it('while Bank NIFTY is read the NIFTY 50 list stays, every company card marked Updating, no loading words', () => {
    const held = heldChoice(first.keep, bank, null, false, false);
    const universe = universeShown({data: null, error: '', held, name: 'NIFTY BANK'});
    expect(universe).toMatchObject({status: 'SWITCHING', name: answerFor('NIFTY').name, switchingTo: 'NIFTY BANK'});
    const cards = cardsOf('BANKNIFTY', universe);
    expect(cards.map(c => c.id)).toEqual(cardsOf('NIFTY').map(c => c.id));
    for (const id of ['moves', 'sectors', 'heat']) {
      const c = cards.find(x => x.id === id);
      expect(html(c.chip), id).toContain(UPDATING_WORD);
      expect(html(c.body), id).not.toContain('aria-label="Loading companies"');
      expect(c.title, id).not.toMatch(/loading/i);
    }
    const block = renderToStaticMarkup(<IndexBlock value="BANKNIFTY" onChoose={noop} cards={cards} cols={3} />);
    expect(block.match(/data-updating=""/g)).toHaveLength(3);
  });
  it('an index with no list in between is drawn at once, but the next switch still shows the last real list', () => {
    const none = heldChoice(first.keep, sensex, answerFor('SENSEX'), true, false);
    expect(universeShown({data: answerFor('SENSEX'), error: '', held: none, name: 'SENSEX'}).status).toBe('UNSUPPORTED');
    const next = heldChoice(none.keep, bank, null, false, false);
    expect(universeShown({data: null, error: '', held: next, name: 'NIFTY BANK'})).toMatchObject({status: 'SWITCHING', items: answerFor('NIFTY').items});
  });
  it('before any list has answered the cards say loading in place (never an empty page)', () => {
    const universe = universeShown({data: null, error: '', held: heldChoice(null, nifty, null, false), name: 'NIFTY 50'});
    expect(universe.status).toBe('LOADING');
    expect(cardsOf('NIFTY', universe).map(c => c.id)).toEqual(cardsOf('NIFTY').map(c => c.id));
  });
  it('a failed company read asks again soon (it waited a whole poll period)', () => {
    expect(universeWaiting(null, 'Company list could not be read')).toBe(true);
    expect(universeWaiting({status: 'OK', pending: 0}, '')).toBe(false);
    expect(universeWaiting({status: 'OK', pending: 3}, '')).toBe(true);
  });
});

describe('Trades: another account keeps the last view on screen until it answers', () => {
  it('the read of account A shows B\'s view as placeholder (updating), then A\'s', async () => {
    const client = new QueryClient();
    let answer = () => {};
    const opts = account => ({...tradesViewQuery(client, account), refetchInterval: false,
      queryFn: () => new Promise(res => { answer = res; })});
    const observer = new QueryObserver(client, opts('b'));
    const stop = observer.subscribe(() => {});
    answer({rev: 'b-1', parts: {}, builtAt: null});
    await new Promise(r => setTimeout(r, 0));
    observer.setOptions(opts('a'));
    const during = observer.getCurrentResult();
    expect(during.data).toEqual({rev: 'b-1', parts: {}, builtAt: null});
    expect(during.isPlaceholderData).toBe(true);
    answer({rev: 'a-1', parts: {}, builtAt: null});
    await new Promise(r => setTimeout(r, 0));
    expect(observer.getCurrentResult()).toMatchObject({isPlaceholderData: false, data: {rev: 'a-1'}});
    stop();
    client.clear();
  });
});

describe('Charts: the side cards are drawn for every chart', () => {
  it('your trade card is there before the positions answer, and says why after a failed read', () => {
    expect(renderToStaticMarkup(<TradeCard trade={null} samePositions={null} />)).toContain('data-testid="live-chart-no-position"');
    expect(renderToStaticMarkup(<TradeCard trade={null} samePositions={null} positionsProblem="timeout" />)).toContain('could not be read (timeout)');
  });
  it('a chart with no mood keeps the mood card, saying so in one line', () => {
    expect(renderToStaticMarkup(<ChartMoodCard symbol="" />)).toContain(NO_MOOD.replace('&', '&amp;'));
  });
});

describe('Ideas: every idea and every empty choice draws the same case cards', () => {
  const LEVEL = {key: 'level:NIFTY', band: 'watch', group: 'index_level', label: 'NIFTY', kind: 'level', status: 'Waits for the open',
    numbers: [{name: 'CE above', value: '25,337.60'}], underlying: 'NIFTY', why: 'Fires on a close above the last high.',
    case: {why: ['A call alert fires above 25,337.60.'], levels: [{key: 'ce', name: 'CE above', value: '25,337.60'}], chart: {symbol: 'NIFTY'}}};
  const BARE = {key: 'level:NIFTYFPI', band: 'watch', group: 'index_level', label: 'NIFTYFPI', kind: 'level', status: 'Not watched',
    numbers: [], underlying: 'NIFTYFPI', why: 'Not watched yet.'};
  it('a level with a case and one with none: the same ids in the same order, the missing ones said in one line', () => {
    const mood = {symbol: 'NIFTY', mood: null, failed: false, loading: true};
    expect(caseCards(LEVEL, {now: NOW, mood}).map(c => c.id)).toEqual(CASE_IDS);
    const bare = caseCards(BARE, {now: NOW, mood: null});
    expect(bare.map(c => c.id)).toEqual(CASE_IDS);
    expect(html(bare.find(c => c.id === 'row-levels').body)).toContain('No levels recorded for this idea.');
    expect(html(caseCards(LEVEL, {now: NOW, mood}).find(c => c.id === 'row-mood').body)).toContain('Reading the market mood');
  });
  it('a kind, side or underlying with no idea keeps the case cards, each saying so', () => {
    const cards = noIdeaCards();
    expect(cards.map(c => c.id)).toEqual(CASE_IDS);
    for (const c of cards) expect(html(c.body)).toContain(NO_IDEA);
  });
});
