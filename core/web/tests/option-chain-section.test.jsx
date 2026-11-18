// Owner 16 Nov 2026: on the Option chain page the big tables (the full option chain, every strike near the price, where
// readings agree) opened from card buttons, two of them in the page's popup. Now they sit in ONE fixed full-width section
// after every card, always shown, nothing to open; the index and expiry pickers are in its sticky header. Fails on the old
// code: the chain section was drawn only after its button was pressed, the other two were drawers (DRAWERS.matrix,
// DRAWERS.confluence) with launchers on the Near-price signals and Find a contract cards, and there was no expiry picker.
// Mocked data (the shared fixtures), fixed clock; behaviour only, no layout values.
import {afterAll, beforeAll, describe, expect, it} from 'vitest';
import {act} from 'react';
import {renderWithQuery} from './support/render-query';
import {installMiniDom} from './support/mini-dom.js';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import {InsightScreenView, drawerBody, optionsScreen} from '../components/market-insight/InsightScreen.jsx';
import {BIG_TABLES, DRAWERS, TOOLS, expiriesOf} from '../components/market-insight/model.js';
import * as F from './market-insight-fixtures.js';

const noop = () => {};
const UI = {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false};
const CATALOGUE = {symbols: {NIFTY: {state: 'FRESH', lot_size: 65, expiries: ['2026-10-13', '2026-10-20', '2026-10-27']}}};
const DATA = {...SCREEN_DATA, catalogue: F.q(CATALOGUE)};
const props = (over = {}) => ({symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', strike: null,
  now: F.NOW, renderers: FIXTURE_RENDERERS, staleAfter: F.CONTEXT_CONFIG.stale_after_seconds, ui: UI, data: DATA, placed: true,
  actions: new Proxy({}, {get: () => noop}), ...over});
const html = over => renderWithQuery(<InsightScreenView {...props(over)} />);
const section = page => {
  const at = page.indexOf('data-testid="option-tables-section"');
  return at < 0 ? '' : page.slice(page.lastIndexOf('<section', at), page.lastIndexOf('</section>') + 10);
};
const text = h => h.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

describe('Option chain big tables: one fixed section after every card, nothing to open', () => {
  it('no big table is a drawer or a card button any more', () => {
    for (const id of ['chain', 'matrix', 'confluence']) {
      expect(Object.keys(DRAWERS)).not.toContain(id);
      expect([...TOOLS.main, ...TOOLS.more]).not.toContain(id);
      expect(drawerBody(id, {symbol: 'NIFTY', symbols: ['NIFTY'], data: DATA, renderers: FIXTURE_RENDERERS, actions: props().actions, strike: null}, null)).toBeNull();
    }
    const {cards} = optionsScreen({...props(), shellSession: null});
    const faces = cards.map(c => renderWithQuery(<>{c.body}{c.footer || null}{c.detail || null}</>)).join('');
    expect(faces).not.toMatch(/data-chain-launcher|data-drawer-launcher="(matrix|confluence|chain)"/);
  });

  it('shown without any press, after the last card, outside any popup, the three tables in order', () => {
    const page = html({});
    const sec = section(page);
    expect(sec).not.toBe('');
    expect(page.indexOf('data-testid="option-tables-section"')).toBeGreaterThan(page.lastIndexOf('data-card='));
    expect(sec).not.toMatch(/role="dialog"|ui-drawer|data-chain-close|>Close</);
    const order = [...sec.matchAll(/data-big-table="(\w+)"/g)].map(m => m[1]);
    expect(order).toEqual(BIG_TABLES.map(t => t.id));
    expect(text(sec)).toMatch(/Option chain[\s\S]*Every strike near the price[\s\S]*Where readings agree/);
  });

  it('the header holds the index and expiry pickers; the expiries come from the contract catalogue, nearest first', () => {
    const sec = section(html({}));
    const head = sec.slice(sec.indexOf('data-tables-head'), sec.indexOf('</header>'));
    expect(head).toContain('aria-label="Index"');
    expect(head).toMatch(/data-index="NIFTY"[^>]*aria-current="page"|aria-current="page"[^>]*data-index="NIFTY"/);
    expect(head).toContain('aria-label="Expiry"');
    expect([...head.matchAll(/data-expiry="([\d-]+)"/g)].map(m => m[1])).toEqual(['2026-10-13', '2026-10-20', '2026-10-27']);
    expect(head).toMatch(/data-expiry="2026-10-13"[^>]*aria-pressed="true"/);
    expect(text(head)).toContain('(nearest)');
    expect(expiriesOf(CATALOGUE, 'nifty')).toEqual(['2026-10-13', '2026-10-20', '2026-10-27']);
    expect(expiriesOf(null, 'NIFTY')).toEqual([]);
  });

  it('the chain: calls left, strike in the middle, puts right, the ATM row marked (T-3681: one column group at a time)', () => {
    const sec = section(html({}));
    const chain = sec.slice(sec.indexOf('data-big-table="chain"'), sec.indexOf('data-big-table="matrix"'));
    const head = chain.slice(chain.indexOf('<thead'), chain.indexOf('</thead>'));
    const cols = [...head.matchAll(/<th[^>]*>([\s\S]*?)<\/th>/g)].map(m => text(m[1]));
    expect(cols.slice(0, 3)).toEqual(['Calls (CE)', 'Strike', 'Puts (PE)']);
    const atm = SCREEN_DATA.chain.data.atm_strike;
    const rows = [...chain.matchAll(/<tr[^>]*>([\s\S]*?)<\/tr>/g)].map(m => text(m[1]));
    expect(rows.find(r => /\bATM\b/.test(r))).toContain(String(atm));
  });

  // owner 16 Nov 2026 (Option chain item 9: "has a scroll bar too"): the other two tables grow with their rows (no box of
  // their own; only the chain matrix keeps one)
  it('the other two tables are drawn, never in a bounded box of their own', () => {
    const sec = section(html({}));
    for (const id of ['matrix', 'confluence']) {
      const part = sec.slice(sec.indexOf(`data-big-table="${id}"`));
      expect(part.slice(0, part.indexOf('</table>'))).toContain('<table');
      expect(part.slice(0, part.indexOf('</table>'))).not.toContain('data-chain-scroll');
    }
  });
});

describe('Option chain big tables: picking another expiry', () => {
  let createRoot;
  const asked = [];
  beforeAll(async () => {
    installMiniDom();
    for (const make of ['createElement', 'createElementNS']) {
      const orig = document[make]?.bind(document);
      if (orig) document[make] = (...a) => { const el = orig(...a); el.style.setProperty = (k, v) => { el.style[k] = v; }; el.style.removeProperty = k => { delete el.style[k]; }; return el; };
    }
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    globalThis.self ??= globalThis;   // a table's chart library reads `self` while it mounts
    // T-3663: the Option chart is always shown (a full-width row), so the mounted page opens its live price stream
    globalThis.EventSource ??= class { close() {} addEventListener() {} removeEventListener() {} };
    globalThis.fetch = async url => { asked.push(String(url)); return {ok: true, status: 200, json: async () => ({...F.CHAIN, expiry: '2026-10-20'})}; };
    ({createRoot} = await import('react-dom/client'));
  });
  afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });
  const reactProps = el => el[Object.keys(el).find(k => k.startsWith('__reactProps$'))];

  it('reads that expiry\'s chain for the chain table only; the cards keep the nearest', async () => {
    const box = document.createElement('div');
    const root = createRoot(box);
    const {QueryClient, QueryClientProvider} = await import('@tanstack/react-query');
    const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
    // T-4052: the always-open Price vs OI and Strike build-up lab cards hold date pickers (<select>) this mini DOM cannot draw; not under test here
    act(() => root.render(<QueryClientProvider client={client}><InsightScreenView {...props({renderers: {...FIXTURE_RENDERERS, lab: () => null, pvo: () => null}})} /></QueryClientProvider>));
    const pick = box.querySelector('[data-expiry="2026-10-20"]');
    expect(pick).not.toBeNull();
    await act(async () => { reactProps(pick).onClick({preventDefault: noop}); });
    await act(async () => { await new Promise(r => setTimeout(r, 0)); });
    expect(asked.some(u => /market\/option-chain\/NIFTY\?expiry=2026-10-20/.test(u))).toBe(true);
    expect(box.querySelector('[data-expiry="2026-10-20"]').getAttribute('aria-pressed')).toBe('true');
    // the other two tables say they stay on the nearest expiry
    expect(box.querySelector('[data-big-table="matrix"]').textContent).toContain('Nearest expiry.');
    act(() => root.unmount());
  });
});
