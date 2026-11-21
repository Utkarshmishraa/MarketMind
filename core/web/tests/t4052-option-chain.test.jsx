// T-4052 (owner 17 Nov 2026, pasted from the Option chain page): holes, a signal card whose tabs and indices did not all
// answer, Price vs OI and the Strike build-up lab in popups, a Levels line that said nothing useful, two opposite OTT
// statements in one line, 'NOT_APPLICABLE: signals only, no trading bot in this build' on screen, and an index choice that
// made the cards show and hide. Fails on the old code: every block below. SIMULATED fixtures, fixed clock
// (market-insight-fixtures.js NOW); behaviour only, no layout values or pixels.
import {afterAll, beforeAll, describe, expect, it} from 'vitest';
import {act} from 'react';
import {renderWithQuery} from './support/render-query';
import {installMiniDom} from './support/mini-dom.js';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import AtmSignalsTable, {barsWords, noneLine, topOttWords} from '../components/market-insight/AtmSignalsTable.jsx';
import {InsightScreenView, oiAnswered, shownWords} from '../components/market-insight/InsightScreen.jsx';
import {heldChoice} from '../lib/held-choice';
import {BIG_TABLES, DRAWERS, TOOL_ROWS} from '../components/market-insight/model.js';
import {checkNow} from '../components/market-insight/check-now.js';
import {LAYOUT} from '../lib/ui-layout.js';
import {indexName} from '../lib/indices.js';
import * as F from './market-insight-fixtures.js';

const noop = () => {};
const text = h => h.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim();
const UI = {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false};
const INDICES = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'BANKEX'].map(symbol => ({symbol, label: symbol, recorded: true}));
const page = (props = {}) => renderWithQuery(<InsightScreenView symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q="q1" strike={null}
  now={F.NOW} actions={new Proxy({}, {get: () => noop})} renderers={FIXTURE_RENDERERS} staleAfter={180} ui={UI} data={SCREEN_DATA} placed drawPending {...props} />);

describe('the signal card follows the page index and every tab answers', () => {
  let createRoot;
  beforeAll(async () => {
    installMiniDom();
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    ({createRoot} = await import('react-dom/client'));
  });
  afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });
  const reactProps = el => el[Object.keys(el).find(k => k.startsWith('__reactProps$'))];
  const mount = props => {
    const box = document.createElement('div');
    const root = createRoot(box);
    act(() => root.render(<AtmSignalsTable data={F.ATM} loading={false} session={F.OPEN} now={F.NOW} indices={INDICES} {...props} />));
    const press = label => { const b = box.querySelectorAll('[aria-pressed]').find(x => x.textContent.startsWith(label)); act(() => reactProps(b).onClick()); };
    return {box, root, press, rerender: p => act(() => root.render(<AtmSignalsTable data={F.ATM} loading={false} session={F.OPEN} now={F.NOW} indices={INDICES} {...props} {...p} />))};
  };

  it('has no index picker of its own (the page picks the index once)', () => {
    const html = renderWithQuery(<AtmSignalsTable data={F.ATM} loading={false} session={F.OPEN} now={F.NOW} symbol="NIFTY" />);
    expect(html).not.toContain('ATM signals index');
    expect(text(html)).not.toMatch(/INDEX:/);
  });

  it('every tab gives rows or one plain line for the index, never a filter code; the tab stays when the index changes', () => {
    const m = mount({symbol: 'NIFTY'});
    m.press('Short build-up');
    expect(m.box.querySelector('[data-testid="atm-none"]')).toBe(null);   // the 25050 CE short build-up row
    // BANKNIFTY has no rows in this read: the same tab says so in one line
    m.rerender({symbol: 'BANKNIFTY'});
    expect(m.box.textContent).toContain(noneLine('SELLER', 'BANKNIFTY'));
    expect(m.box.textContent).not.toMatch(/filter mode|"SELLER"|"BUYER"/);
    m.rerender({symbol: 'SENSEX'});
    expect(m.box.textContent).toContain('ATM ± 2 signals are not recorded for SENSEX');
    m.press('Long build-up');
    expect(m.box.textContent).toContain('ATM ± 2 signals are not recorded for SENSEX');
    act(() => m.root.unmount());
  });

  it('Top rule matches lists the covered indices and names the page indices this read does not cover', () => {
    const m = mount({symbol: 'SENSEX'});
    // REOPENED 19 Nov 2026 (live: 'Top rule matches (4 indices)' of 7 recorded): the tab counts against the page's indices
    expect(m.box.textContent).toContain('Top rule matches (2 of 6 indices)');
    expect(m.box.textContent).not.toContain('Top rule matches (2 indices)');
    m.press('Top rule matches');
    const t = m.box.textContent;
    expect(t).toContain(`Not recorded by this read: ${['FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'BANKEX'].map(x => indexName(x)).join(', ')}.`);
    expect(t).toContain('Highest-scoring rule match');
    act(() => m.root.unmount());
  });

  it('no internal code on screen: no NOT_APPLICABLE, no status codes', () => {
    const atm = {...F.ATM, data: [{...F.ATM.data[0], bot_status: 'NOT_APPLICABLE: signals only, no trading bot in this build',
      technical_indicators: {...F.ATM.data[0].technical_indicators, adx_status: 'INSUFFICIENT_DATA: needs 28 bars, have 3'}}]};
    const m = mount({symbol: 'NIFTY', data: atm});
    expect(m.box.textContent).not.toMatch(/NOT_APPLICABLE|INSUFFICIENT_DATA|trading bot/);
    expect(m.box.textContent).toContain('ADX not read yet: 3 of 28 bars');
    m.press('Top rule matches');
    expect(m.box.textContent).not.toMatch(/NOT_APPLICABLE|trading bot/);
    act(() => m.root.unmount());
    expect(barsWords('OK', 'ADX')).toBe('');
  });
});

describe('the OTT words state one fact', () => {
  const entry = F.ATM.data[0];
  it('the leg under its OTT reads "under", never "above" beside it', () => {
    const e = {...entry, strikes_matrix: entry.strikes_matrix.map(r => (r.strike === 25050 ? {...r, call: {...r.call, opt_above_ott: false}} : r))};
    const t = {...entry.best_seller_trade, rule_match: 'Option price above its OTT line (rule match, unvalidated; not a confirmation)'};
    expect(topOttWords(e, t)).toBe('Option under its OTT');
    const html = text(renderWithQuery(<AtmSignalsTable data={{...F.ATM, data: [{...e, best_seller_trade: t}]}} loading={false} session={F.OPEN} now={F.NOW} symbol="NIFTY" />));
    expect(html).not.toContain('Option price above its OTT line');
  });
  it('above, and not read for want of bars, from the leg', () => {
    expect(topOttWords(entry, entry.best_buyer_trade)).toBe('Option above its OTT');
    const e = {...entry, strikes_matrix: entry.strikes_matrix.map(r => ({...r, call: {...r.call, opt_above_ott: null}}))};
    expect(topOttWords(e, entry.best_buyer_trade)).toBe('Option OTT not read (not enough option bars)');
  });
});

describe('Price vs OI and the Strike build-up lab are always-open cards, never popups', () => {
  it('both are full-width cards drawn on the page, and no drawer holds them', () => {
    expect(LAYOUT.grid.fullRow).toEqual(expect.arrayContaining(Object.values(TOOL_ROWS)));
    const html = page();
    for (const id of Object.values(TOOL_ROWS)) expect(html).toContain(`data-card="${id}"`);
    expect(html).toContain('data-tool-row="pvo"');
    expect(html).toContain('data-tool-row="lab"');
    expect(DRAWERS.pvo.desc).not.toMatch(/only when opened/);
  });
});

describe('no holes: the big tables are full-width rows, one under the other', () => {
  it('no table is paired half-width beside another', () => {
    const html = page();
    expect(html).not.toMatch(/data-span=/);
    expect(BIG_TABLES.every(t => !('shape' in t))).toBe(true);
    expect([...html.matchAll(/data-big-table="(\w+)"/g)].map(m => m[1])).toEqual(BIG_TABLES.map(t => t.id));
  });
});

describe('one card order for every index; the last answer stays, marked updating', () => {
  it('the grid has one label (so one saved order and place) whichever index is shown', () => {
    const nifty = page();
    const bank = page({symbol: 'BANKNIFTY', symbols: ['BANKNIFTY', 'NIFTY']});
    expect(nifty).toContain('aria-label="Option chain: cards"');
    expect(bank).toContain('aria-label="Option chain: cards"');
  });

  it('the shared held-choice rule keeps drawing the last index until the picked one answers (T-4056)', () => {
    const nifty = {oi: {data: F.OI, error: ''}};
    const pending = {oi: {data: null, error: '', loading: true}};
    const held = (h, sym, reads) => heldChoice(h, sym, reads, oiAnswered(reads));
    const first = held(null, 'NIFTY', nifty);
    expect(first.choice).toBe('NIFTY');
    const switching = held(first.keep, 'BANKNIFTY', pending);
    expect(switching.choice).toBe('NIFTY');
    expect(switching.value).toBe(nifty);
    expect(switching.updating).toBe('BANKNIFTY');
    const failed = held(switching.keep, 'BANKNIFTY', {oi: {data: null, error: 'Not tracked for this index'}});
    expect(failed.choice).toBe('BANKNIFTY');
    const answered = held(switching.keep, 'BANKNIFTY', {oi: {data: {...F.OI, symbol: 'BANKNIFTY'}, error: ''}});
    expect(answered.choice).toBe('BANKNIFTY');
    expect(held(null, 'NIFTY', pending).choice).toBe('NIFTY');   // first load: nothing to hold
  });
  it('the line over the cards names the index shown, and says when another is loading', () => {
    expect(shownWords('NIFTY', null, F.OI)).toMatch(/^NIFTY 50 options/);
    // T-4278: the line over the cards gives the same 'as of' as the cards' own state chips: the last stored snapshot, not
    // the time the answer was served after the close
    expect(shownWords('NIFTY', null, {timestamp: '2026-11-19T16:59:00+05:30', snapshot_last: '2026-11-19T15:39:00+05:30'})).toBe('NIFTY 50 options as of 15:39 IST.');
    expect(shownWords('NIFTY', null, {timestamp: '2026-11-19T16:59:00+05:30'})).toBe('NIFTY 50 options as of 16:59 IST.');
    const html = page({updating: 'BANKNIFTY'});
    expect(html).toContain('data-updating="BANKNIFTY"');
    expect(text(html)).toContain('Loading Bank NIFTY… the cards still show NIFTY 50');
  });
});

describe('Levels says which strikes to watch, how far, as of when, and what a close beyond them means', () => {
  it('the line has the numbers, the time and the label', () => {
    const levels = checkNow({name: 'NIFTY 50', oi: F.OI, spot: 25010.5}).lines.find(l => l.id === 'levels').text;
    expect(levels).toMatch(/^Watch 25,200 \(most calls, 190 pts above\) and 24,900 \(most puts, 110 pts below\), as of \d\d:\d\d IST;/);
    expect(levels).toContain('a close above 25,200 puts the calls open there in the money');
    expect(levels).toContain('a close below 24,900 puts the puts open there in the money');
    expect(levels).toContain('Max pain 24,950');
    expect(levels).toContain('not tested as price barriers');
  });
  it('without a price it gives the strikes without distances; without walls it says they are not read', () => {
    expect(checkNow({name: 'NIFTY 50', oi: F.OI, spot: null}).lines.find(l => l.id === 'levels').text).toMatch(/^Watch 25,200 \(most calls\) and 24,900 \(most puts\)/);
    expect(checkNow({name: 'NIFTY 50', oi: {}, spot: 25000}).lines.find(l => l.id === 'levels').text).toBe('The option positions are not read yet.');
  });
});
