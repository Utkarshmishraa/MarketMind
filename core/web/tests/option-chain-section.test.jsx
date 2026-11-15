// Owner 16 Nov 2026: on the Option chain page the Full option chain (Find a contract) opened in the page's popup, too much
// data for it. Now it opens its own section below every card, with a Close button, scrolled into view, every column the
// popup had (calls left, strike in the middle, puts right, ATM marked) and a header row. Fails on the old code: there was
// no Full option chain section and no chain launcher (only the `chain` drawer). Mocked data (the shared fixtures), fixed
// clock; behaviour only, no layout values.
import {afterAll, beforeAll, describe, expect, it} from 'vitest';
import {act, useState} from 'react';
import {renderWithQuery} from './support/render-query';
import {installMiniDom} from './support/mini-dom.js';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import {InsightScreenView, drawerBody} from '../components/market-insight/InsightScreen.jsx';
import {DRAWERS} from '../components/market-insight/model.js';
import * as F from './market-insight-fixtures.js';

const noop = () => {};
const UI = {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false};
const props = (over = {}) => ({symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', strike: null,
  now: F.NOW, renderers: FIXTURE_RENDERERS, staleAfter: F.CONTEXT_CONFIG.stale_after_seconds, ui: UI, data: SCREEN_DATA, placed: true,
  actions: new Proxy({}, {get: () => noop}), ...over});
const html = over => renderWithQuery(<InsightScreenView {...props(over)} />);
const section = page => {
  const at = page.indexOf('data-testid="option-chain-section"');
  return at < 0 ? '' : page.slice(page.lastIndexOf('<section', at), page.indexOf('</section>', at) + 10);
};
const text = h => h.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

describe('Full option chain: its own section below the cards, not a popup', () => {
  it('the chain is no longer a drawer; Find a contract holds the Full option chain button', () => {
    expect(Object.keys(DRAWERS)).not.toContain('chain');
    expect(drawerBody('chain', {symbol: 'NIFTY', symbols: ['NIFTY'], data: SCREEN_DATA, renderers: FIXTURE_RENDERERS, actions: props().actions, strike: null}, null)).toBeNull();
    const page = html({});
    expect(page).toContain('data-chain-launcher=""');
    expect(text(page)).toContain('Full option chain');
    expect(section(page)).toBe('');   // closed until it is asked for
  });

  it('opened: the chain renders in the section after every card, outside any popup, with a Close button', () => {
    const page = html({chainAt: 1});
    const sec = section(page);
    expect(sec).not.toBe('');
    // below all the cards: the section comes after the card grid's last card
    expect(page.indexOf('data-testid="option-chain-section"')).toBeGreaterThan(page.lastIndexOf('data-card='));
    expect(sec).not.toMatch(/role="dialog"|ui-drawer/);
    expect(page).not.toMatch(/data-drawer="chain"/);
    expect(sec).toMatch(/<button[^>]*data-chain-close=""[^>]*>Close<\/button>/);
    expect(text(sec)).toContain('Option chain matrix');
  });

  it('keeps every column the popup had: calls left, strike in the middle, puts right, a header row, the ATM row marked', () => {
    const sec = section(html({chainAt: 1}));
    const head = sec.slice(sec.indexOf('<thead'), sec.indexOf('</thead>'));
    const cols = [...head.matchAll(/<th[^>]*>([\s\S]*?)<\/th>/g)].map(m => text(m[1]));
    expect(cols).toHaveLength(3);
    expect(cols[0]).toMatch(/^Calls \(CE\)/);
    expect(cols[1]).toBe('Strike');
    expect(cols[2]).toMatch(/^Puts \(PE\)/);
    // the strike column's controls the popup had: index, range, side focus and metric
    for (const label of ['Chain symbol', 'Chain range', 'Side focus', 'Metric']) expect(sec).toContain(`aria-label="${label}"`);
    const atm = SCREEN_DATA.chain.data.atm_strike;
    const rows = [...sec.matchAll(/<tr[^>]*>([\s\S]*?)<\/tr>/g)].map(m => text(m[1]));
    expect(rows.filter(r => /\bATM\b/.test(r))).toHaveLength(1);
    expect(rows.find(r => /\bATM\b/.test(r))).toContain(String(atm));
  });
});

describe('Full option chain: open, scroll into view, Close', () => {
  let createRoot;
  const scrolled = [];
  beforeAll(async () => {
    installMiniDom();
    // the mini DOM's style is a plain object; the chain's heat cells set inline colours through setProperty
    for (const make of ['createElement', 'createElementNS']) {
      const orig = document[make]?.bind(document);
      if (orig) document[make] = (...a) => { const el = orig(...a); el.style.setProperty = (k, v) => { el.style[k] = v; }; el.style.removeProperty = k => { delete el.style[k]; }; return el; };
    }
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    const proto = Object.getPrototypeOf(document.createElement('section'));
    proto.scrollIntoView = function scrollIntoView() { scrolled.push(this.getAttribute('data-testid')); };
    ({createRoot} = await import('react-dom/client'));
  });
  afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

  // the page's own state for the section (InsightScreen: chainAt, openChain, closeChain)
  function Page() {
    const [chainAt, setChainAt] = useState(0);
    const actions = new Proxy({openChain: () => setChainAt(n => n + 1), closeChain: () => setChainAt(0)}, {get: (o, k) => o[k] || noop});
    return <InsightScreenView {...props({chainAt, actions})} />;
  }
  const reactProps = el => el[Object.keys(el).find(k => k.startsWith('__reactProps$'))];
  const press = el => act(() => reactProps(el).onClick({preventDefault: noop, stopPropagation: noop}));

  it('the Find a contract button opens the section and scrolls it into view; Close removes it', async () => {
    const box = document.createElement('div');
    const root = createRoot(box);
    const {QueryClient, QueryClientProvider} = await import('@tanstack/react-query');
    const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
    act(() => root.render(<QueryClientProvider client={client}><Page /></QueryClientProvider>));
    expect(box.querySelector('[data-testid="option-chain-section"]')).toBeNull();
    press(box.querySelector('[data-chain-launcher]').querySelector('[aria-controls="option-chain-section"]'));
    expect(box.querySelector('[data-testid="option-chain-section"]')).not.toBeNull();
    expect(scrolled).toContain('option-chain-section');
    press(box.querySelector('[data-chain-close]'));
    expect(box.querySelector('[data-testid="option-chain-section"]')).toBeNull();
    act(() => root.unmount());
  });
});
