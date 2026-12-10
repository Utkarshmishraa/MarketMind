// Owner, 7 Nov 2026: News "Your trades and holdings" showed only M&M and "move n/a" with the market closed. Every symbol
// you hold or trade gets a line from ONE server read (its stories, or plainly none found); indices match by their names; a
// closed-market move carries the session it belongs to, and n/a carries its reason. SIMULATED stories and reads.
import {aboutNames, storiesOn} from '../lib/story-match';
import {describe, expect, it} from 'vitest';
import React from 'react';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {Move} from '../components/ai/news/NewsBoard';
import {holdingLines, holdingsAbout, moveFacts, NO_STORY_LINE, positionSymbols, symbolsNeedingPrice} from '../components/ai/news/priority';
import {newsKpis} from '../components/ai/news/news-screens';
import {newsQuery} from '../hooks/useNews';
import {DAYS_IN_CARD, recordedDaysCard} from '../components/backtesting/BacktestTestDayRuns.jsx';
import {istDateWeekday} from '../lib/ist-format';
import type {StoryView} from '../components/ai/news/model';

const story = (key: string, title: string, symbols: string[] = [], at = '2026-11-06T10:00:00+05:30') =>
  ({key, id: key, title, symbols, publishedAt: at, india: false, outletCount: 1}) as unknown as StoryView;
const KITE = ['FORCEMOT26NOV19000CE', 'HEROMOTOCO26NOV5500PE', 'M&M26NOV3300CE', 'TORNTPHARM26NOV4800CE', 'NIFTY26N1125000CE', 'BANKNIFTY26NOV56000PE']
  .map((symbol) => ({symbol, qty: 75}));
const POSITIONS = positionSymbols(KITE);
const STORIES = [
  story('hero', 'F&O: Analyst recommends Bull spread strategy on Hero MotoCorp, PNB', ['HEROMOTOCO', 'PNB']),
  story('mm', 'M&M shares surge 5% after Q2 results', ['M&M']),
  story('bank', 'Nifty Bank jumps 3%, Financials 4%', ['NIFTYBANK']),
  story('both', 'Pre-Market Commentary on Nifty & Bank Nifty for 5th November', ['NIFTY50', 'NIFTYBANK']),
  story('nifty', 'Opening Bell: Sensex Surges, Nifty 50 Jumps 395 Points', ['SENSEX', 'NIFTY50']),
  story('oil', 'Crude oil slips below 60 dollars'),
];

describe('your trades and holdings: a line per symbol, from one read', () => {
  it('counts an option position as its underlying', () => {
    expect(POSITIONS.sort()).toEqual(['BANKNIFTY', 'FORCEMOT', 'HEROMOTOCO', 'M&M', 'NIFTY', 'TORNTPHARM']);
  });

  it('gives every symbol a line: its stories, or plainly that none was found', () => {
    const rows = holdingLines(STORIES, {positions: POSITIONS}, 'ok');
    expect(rows.map((r) => r.symbol).sort()).toEqual(['BANKNIFTY', 'FORCEMOT', 'HEROMOTOCO', 'M&M', 'NIFTY', 'TORNTPHARM']);
    const by = Object.fromEntries(rows.map((r) => [r.symbol, r]));
    expect(by.HEROMOTOCO.stories.map((s) => s.key)).toEqual(['hero']);
    expect(by.FORCEMOT.stories).toEqual([]);
    expect(by.FORCEMOT.note).toBe(NO_STORY_LINE);
    expect(by.TORNTPHARM.note).toBe('No story in this window');   // T-3952: the read covers the chosen window
    expect(by['M&M'].note).toBeUndefined();
    expect(rows.findIndex((r) => r.symbol === 'FORCEMOT')).toBeGreaterThan(rows.findIndex((r) => r.symbol === 'HEROMOTOCO'));
  });

  it('matches an index by the news tag, never by a word of the headline', () => {
    expect(storiesOn(STORIES, 'BANKNIFTY').map((s) => s.key).sort()).toEqual(['bank', 'both']);
    expect(storiesOn(STORIES, 'NIFTY').map((s) => s.key).sort()).toEqual(['both', 'nifty']);
    expect(storiesOn([story('untagged', 'NIFTY 50 slips at the close')], 'NIFTY')).toEqual([]);
    expect(aboutNames('BANKNIFTY')).toEqual(['BANKNIFTY', 'NIFTYBANK']);
  });

  it('never claims "no story" when the read failed, is pending or was cut', () => {
    expect(holdingLines([], {positions: ['FORCEMOT']}, 'failed')[0].note).toContain('not checked');
    expect(holdingLines([], {positions: ['FORCEMOT']}, 'loading')[0].note).not.toBe(NO_STORY_LINE);
    expect(holdingLines([], {positions: ['FORCEMOT']}, 'cut')[0].note).not.toBe(NO_STORY_LINE);
  });

  it('shows a story held twice (the read and a loaded page) once', () => {
    const rows = holdingLines([...STORIES, ...STORIES], {positions: ['M&M']}, 'ok');
    expect(rows[0].stories).toHaveLength(1);
  });

  it('asks once: one key, whatever order the reads answered in', () => {
    const one = holdingsAbout({positions: ['NIFTY', 'M&M'], holdings: ['SBIN']});
    const two = holdingsAbout({positions: ['M&M', 'NIFTY'], holdings: ['SBIN', 'M&M']});
    expect(one).toBe(two);
    expect(one.split(',')).toEqual(expect.arrayContaining(['M&M', 'SBIN', 'NIFTY', 'NIFTY50']));
    const key = (about: string) => newsQuery({windowHours: 72, offset: 0, limit: 200, region: 'ALL', about}).queryKey;
    expect(key(one)).toEqual(key(two));
  });

  it('asks nothing for a viewer whose personal reads are refused (T-1981)', () => {
    expect(holdingsAbout({positions: positionSymbols(undefined), holdings: []})).toBe('');
    expect(holdingLines(STORIES, {positions: [], holdings: []}, 'ok')).toEqual([]);
  });

  it('counts only the stocks with a story on the tile', () => {
    const rows = holdingLines(STORIES, {positions: ['M&M', 'FORCEMOT']}, 'ok');
    const kpis = newsKpis([{items: []}], {stories: [], view: {mine: rows, watch: [], other: [], market: []}, now: Date.parse('2026-11-07T10:00:00+05:30')});
    expect(kpis[0].value).toBe('1');
  });
});

describe('the move with the market closed', () => {
  const PRICES = {prices: [
    {symbol: 'M&M', ltp: 3287.2, close: 3127.5, priceBasis: 'DAY_CLOSE', priceAsOf: '2026-11-06T15:29:12+05:30'},
    {symbol: 'HDFCBANK', ltp: 0, close: 0, priceBasis: 'NONE', priceAsOf: null},
    {symbol: 'OLD', ltp: 50, close: 0, priceBasis: 'CANDLE_CLOSE', priceAsOf: '2026-10-22'},
  ]};
  const INDICES_READ = {indices: [{symbol: 'NIFTY', percent_change: 0.5, last_session: {date: '2026-11-06', change_pct: 2.01}}]};

  it('labels a last-session move with its session, never "today"', () => {
    const {moves, notes} = moveFacts({prices: PRICES, offMarket: true});
    expect(moves.get('M&M')).toBeCloseTo(5.106, 2);
    expect(notes.get('M&M')?.session).toBe('Fri 6 Nov');
    const html = render(<Move pct={moves.get('M&M') as number} session="Fri 6 Nov" />);
    expect(html).toContain('+5.11% · Fri 6 Nov');
    expect(html).not.toContain('today');
  });

  it('in session takes Kite holdings day change; off-market the price read of the last session (T-3814)', () => {
    expect(moveFacts({holdingRows: [{symbol: 'INFY', dayChangePct: 1.2}], indices: INDICES_READ}).moves.get('INFY')).toBe(1.2);
    // live 17 Nov 08:29: Kite's holdings said 0.00 before the open; SBIN closed 1090.5 on Mon 16 Nov against 1080
    const SBIN = {prices: [{symbol: 'SBIN', ltp: 1090.5, close: 1080, priceBasis: 'DAY_CLOSE', priceAsOf: '2026-11-16T15:29:13+05:30'}]};
    const off = moveFacts({holdingRows: [{symbol: 'SBIN', dayChangePct: 0}], prices: SBIN, offMarket: true});
    expect(off.moves.get('SBIN')).toBeCloseTo(0.972, 2);              // old code: 0 (Kite's holdings figure won)
    expect(off.notes.get('SBIN')?.session).toBe('Mon 16 Nov');
    const asked = moveFacts({holdingRows: [{symbol: 'SBIN', dayChangePct: 0}], offMarket: true});
    expect(asked.moves.has('SBIN')).toBe(false);                      // so the page asks the price read for it
  });

  it('takes an index move from the index read: the last session off-market, today in session', () => {
    expect(moveFacts({indices: INDICES_READ, offMarket: true}).moves.get('NIFTY')).toBe(2.01);
    expect(moveFacts({indices: INDICES_READ, offMarket: true}).notes.get('NIFTY')?.session).toBe('Fri 6 Nov');
    const live = moveFacts({indices: INDICES_READ});
    expect(live.moves.get('NIFTY')).toBe(0.5);
    expect(live.notes.get('NIFTY')?.session).toBeUndefined();
    expect(symbolsNeedingPrice({mine: holdingLines([], {positions: ['NIFTY', 'SBIN']}, 'ok'), watch: []}, new Map())).toEqual(['SBIN']);
  });

  it('gives the reason on hover when the move is truly unknown', () => {
    const {moves, notes} = moveFacts({prices: PRICES, asked: ['HDFCBANK', 'OLD', 'GONE'], offMarket: true});
    expect(moves.has('HDFCBANK')).toBe(false);
    expect(notes.get('HDFCBANK')?.reason).toContain('market is closed');
    expect(notes.get('OLD')?.reason).toContain('no earlier close');
    expect(notes.get('GONE')?.reason).toContain('did not answer');
    const html = render(<Move pct={null} reason={notes.get('HDFCBANK')?.reason} />);
    expect(html).toContain('move n/a');
    expect(html).toContain('market is closed');
    expect(moveFacts({asked: ['X'], priceFailed: true}).notes.get('X')?.reason).toContain('failed');
  });

  it('carries the session and the reason on the row', () => {
    const facts = moveFacts({prices: PRICES, asked: ['HDFCBANK'], offMarket: true});
    const rows = holdingLines([], {positions: ['M&M', 'HDFCBANK'], ...facts}, 'ok');
    const by = Object.fromEntries(rows.map((r) => [r.symbol, r]));
    expect(by['M&M'].move.session).toBe('Fri 6 Nov');
    expect(by['M&M'].move.text).toBe('+5.11% on Fri 6 Nov');
    expect(by.HDFCBANK.move.pct).toBeNull();
    expect(by.HDFCBANK.move.reason).toContain('market is closed');
  });
});

describe('Backtest, Test a day: the Recorded days list', () => {
  const day = (n: number) => ({id: `run-${n}`, session: `2026-10-${String(n + 1).padStart(2, '0')}`, state: 'NOT_RUN', text: 'Not run', canShow: false});
  const many = Array.from({length: DAYS_IN_CARD + 5}, (_, n) => day(n));

  it('keeps the first days on the card and the others under "more", every day reachable', () => {
    const card = recordedDaysCard(many, 'TEST');
    const face = render(card.body as React.ReactElement), more = render(card.full as React.ReactElement);
    // T-3404: a day reads as "Thu 1 Oct" (the one IST formatter), not 2026-10-01
    const shown = (row: {session: string}) => istDateWeekday(row.session);
    for (const row of many.slice(0, DAYS_IN_CARD)) { expect(face).toContain(shown(row)); expect(more).not.toContain(shown(row)); expect(face).not.toContain(row.session); }
    for (const row of many.slice(DAYS_IN_CARD)) { expect(more).toContain(shown(row)); expect(face).not.toContain(shown(row)); }
    expect(card.count).toBe(many.length);
  });

  it('has no "more" for a short list, and says so when there is no day', () => {
    expect(recordedDaysCard(many.slice(0, 2), 'TEST').full).toBeUndefined();
    expect(render(recordedDaysCard([], 'TEST').body as React.ReactElement)).toContain('No day tested yet');
  });
});
