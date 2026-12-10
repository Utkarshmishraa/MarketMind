// T-3980 / T-3981 web part (live 17-19 Nov 2026, BANKEX and NIFTY FPI 150): 'Live' beside 'Not live: last quote is old',
// STRONG BULLISH per strike on strikes that did not trade, walls / puts vs calls / straddle / volatility stated with no
// stale or 'no trades near the price' mark. market-data now serves `no_direction` {word, reason}, `freshness` and
// `near_price` on the positions, confluence, decision, smart-money and ATM reads (market_data tests
// test_t3980_stale_or_untraded_no_word.py); the page draws them. Fails on the old code: the chip said Live, the rows drew
// the service-less bias, the tiles drew figures unmarked. SIMULATED fixtures, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {ConfluenceTable, ConfluenceView, confluenceLean} from '../components/market-insight/OptionConfluenceTab.jsx';
import {costLead, nearPriceLead, optionsKpis} from '../components/market-insight/options-model.js';
import {dataState} from '../components/market-insight/lib/labels.js';
import {NO_TRADES, NOT_LIVE, readMark} from '../components/market-insight/lib/read-marks.js';
import {SourceBadge} from '../components/market-insight/ui.jsx';
import * as F from './market-insight-fixtures.js';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const STALE = {word: NOT_LIVE, reason: 'Not live: oldest ATM +-2 quote is 1353 s old (limit 120 s)'};
const UNTRADED = {word: NO_TRADES, reason: 'No trades near the price: 3 of 5 strikes within 2 strikes of the price have a call or put with no trades today or no open positions (70100, 70200, 70300)'};
const stale = {source: 'KITE_STALE', freshness: {reason: 'oldest ATM +-2 quote is 1353 s old (limit 120 s)', band_age_seconds: 1353}, no_direction: STALE};
const untraded = {near_price: {state: NO_TRADES, reason: 'strikes idle', idle_strikes: [70100]}, no_direction: UNTRADED};

// the old answers said STRONG BULLISH on every row; the service now says NOT_LIVE / NO_TRADES and no score
const bankex = extra => ({...F.CONFLUENCE, symbol: 'BANKEX', ...extra,
  summary: {...F.CONFLUENCE.summary, overall_bias: extra?.no_direction?.word || 'STRONG BULLISH', confluence_score: extra?.no_direction ? null : 100},
  strikes: F.CONFLUENCE.strikes.map(r => ({...r, confluence: {...r.confluence, final_bias: extra?.no_direction?.word || 'STRONG BULLISH', score: extra?.no_direction ? null : 77.8}}))});

describe('T-3980: readMark is the one reading of the service words', () => {
  it('the served no_direction, the untraded near_price and a stale source each mark; a live traded read does not', () => {
    expect(readMark(stale)).toMatchObject({word: NOT_LIVE, label: 'Not live', reason: 'oldest ATM +-2 quote is 1353 s old (limit 120 s)'});
    expect(readMark(untraded)).toMatchObject({word: NO_TRADES, label: 'No trades near the price'});
    expect(readMark({source: 'KITE_STALE'})).toMatchObject({word: NOT_LIVE});                       // an older answer
    expect(readMark({near_price: {state: NO_TRADES, reason: 'x'}})).toMatchObject({word: NO_TRADES});
    expect(readMark(F.OI, F.CHAIN, null, undefined)).toBeNull();
    expect(readMark(null, F.OI, stale)).toMatchObject({word: NOT_LIVE});                          // unread reads are skipped
  });
});

describe('T-3980: one freshness truth on the confluence card', () => {
  it('a stale chain: no Live chip, no source chip saying live Kite data, the state line says Not live', () => {
    const html = renderWithQuery(<ConfluenceView symbol="BANKEX" setSymbol={() => {}} range={2} setRange={() => {}} filter="ALL" setFilter={() => {}}
      data={bankex(stale)} error="" loading={false} session={F.OPEN} now={F.NOW} compact />);
    const t = text(html);
    expect(t).toContain('Not live');
    expect(t).not.toMatch(/\bLive\b/);          // old code: 'Live' / 'KITE · live Kite data' beside 'Not live'
    expect(t).not.toContain('live Kite data');
    expect(html).not.toContain('data-kind="LIVE"');
  });
  it('an untraded chain: no Live either, the reason is the service\'s', () => {
    const t = text(renderWithQuery(<ConfluenceView symbol="BANKEX" setSymbol={() => {}} range={2} setRange={() => {}} filter="ALL" setFilter={() => {}}
      data={bankex(untraded)} error="" loading={false} session={F.OPEN} now={F.NOW} compact />));
    expect(t).toContain('No trades near the price');
    expect(t).toContain('3 of 5 strikes');
    expect(t).not.toMatch(/\bLive\b/);
  });
  it('the dataState and the source badge never say live for a marked read, whatever its source says', () => {
    const marked = {...F.CONFLUENCE, source: 'KITE_LIVE', ...untraded};
    expect(dataState({data: marked, session: F.OPEN, now: F.NOW, staleAfter: 120}).label).toBe('No trades near the price');
    expect(dataState({data: F.CONFLUENCE, session: F.OPEN, now: F.NOW, staleAfter: 120}).label).toBe('Live');
    const html = renderWithQuery(<SourceBadge data={marked} />);
    expect(text(html)).toContain('no trades near the price');
    expect(html).not.toContain('data-tone="live"');
  });
});

describe('T-3980: no per-strike direction on a stale or untraded chain', () => {
  it('rows say Not live / No trades with no score, though the figures stay', () => {
    for (const [extra, word] of [[stale, 'Not live'], [untraded, 'No trades near the price']]) {
      const t = text(renderWithQuery(<ConfluenceTable data={bankex(extra)} filter="ALL" compact />));
      expect(t).toContain(word);
      expect(t).not.toMatch(/STRONG|Strong|Bullish|BULLISH/);    // old code: Strong bullish 77.8 on every strike
      expect(t).toContain('79.00 L');
    }
  });
  it('an older answer (no no_direction) on a stale source is marked here the same way', () => {
    const old = {...bankex(), source: 'KITE_STALE'};
    const t = text(renderWithQuery(<ConfluenceTable data={old} filter="ALL" compact />));
    expect(t).not.toMatch(/Strong|Bullish/i);
    expect(t).toContain('Not live');
  });
  it('the lean tile gives the word and the reason, no score', () => {
    const lean = confluenceLean(bankex(stale));
    expect(lean).toMatchObject({word: 'Not live', score: null});
    expect(lean.note).toContain('1353 s old');
  });
  it('a live traded read keeps its words', () => {
    const t = text(renderWithQuery(<ConfluenceTable data={F.CONFLUENCE} filter="ALL" compact />));
    expect(t).toContain('Bullish');
  });
});

describe('T-3981: the positions tiles, the volatility and the near-price lines carry the mark', () => {
  const oi = extra => ({...F.OI, ...extra});
  it('NOT_LIVE: every figure stays and is marked stale, the reason is in the tile\'s drawer', () => {
    const kpis = optionsKpis({symbol: 'BANKEX', oiQuery: F.q(oi(stale))});
    expect(kpis.map(k => k.value)).toEqual(optionsKpis({symbol: 'BANKEX', oiQuery: F.q(F.OI)}).map(k => k.value));
    for (const k of kpis) { expect(k.stale).toBe(true); expect(String(k.detail)).toContain('1353 s old'); }
    expect(optionsKpis({symbol: 'NIFTY', oiQuery: F.q(F.OI)}).some(k => k.stale)).toBe(false);
  });
  it('NO_TRADES from the service alone (the rows look traded): walls, puts vs calls and straddle say not traded', () => {
    const kpis = optionsKpis({symbol: 'BANKEX', oiQuery: F.q(oi(untraded))});
    for (const id of ['puts', 'calls', 'pcr', 'straddle']) expect(kpis.find(k => k.id === id).value).toBe('Not traded');
    expect(String(kpis.find(k => k.id === 'puts').detail)).toContain('3 of 5 strikes');
  });
  it('the volatility line names the mark; the near-price lean gives no lean', () => {
    const plain = costLead(F.CHAIN, {contract: {strike: 25000, type: 'CE'}, lotSize: 75});
    expect(plain.text).not.toContain('Not live');
    expect(costLead(F.CHAIN, {contract: {strike: 25000, type: 'CE'}, lotSize: 75, mark: readMark(stale)}).text).toContain('Not live: these quotes are old.');
    expect(costLead(F.CHAIN, {contract: {strike: 25000, type: 'CE'}, lotSize: 75, mark: readMark(untraded)}).text).toContain('No trades near the price');
    const near = {counts: {ce: {LONG_BUILDUP: [25000]}, pe: {}}};
    expect(nearPriceLead(near).text).toMatch(/^Calls being bought at 25,000/);
    const marked = nearPriceLead(near, {mark: readMark(stale)});
    expect(marked.text).toMatch(/^Nothing read from these: not live/);
    expect(marked.text).not.toMatch(/Leans (up|down)/);
  });
});
