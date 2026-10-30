import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {caseCards} from '../components/desk/deskCards.jsx';
import {DrawerBody} from '../components/dashboard/ResearchDrawer.jsx';
import {marketContextStatusText} from '../components/desk/MarketContextCard.jsx';
import {niftyAgeText, niftyFactRows} from '../components/desk/NiftyDrawer.jsx';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();

describe('T-2380 Dashboard and Desk fact words', () => {
  it('renders desk fact row codes as words', () => {
    const cards = caseCards({kind: 'watch', hardToExit: true, hardToExitFacts: [
      {key: 'thin', label: 'Exit UNAVAILABLE', value: 'UNAVAILABLE: last trade time not supplied'},
      {key: 'source', label: 'Market data', value: 'KITE_CLOSED'},
      {key: 'held', label: 'Result NOT_HELD', value: 'no position was entered'},
    ]}, {T: null, steps: [], test: false, glossary: {}, aiCore: null, readOnly: true, actions: {}, isAcked: false});
    const html = renderToStaticMarkup(cards.find(card => card.id === 'exit-liquidity').body);
    const shown = text(html);
    expect(shown).toContain('Exit not available');
    expect(shown).toContain('Not available: last trade time not supplied');
    expect(shown).toContain('Kite, last values at the close');
    expect(shown).toContain('Result not held');
    expect(shown).not.toMatch(/UNAVAILABLE|KITE_CLOSED|NOT_HELD/);
  });

  it('renders Dashboard quote status codes as words', () => {
    const html = renderToStaticMarkup(<DrawerBody symbol="NIFTY" item={{currentPrice: 22000, quoteTimestamp: '2026-10-30T03:00:00Z', quoteStatus: 'LAST_CLOSE'}} indexName="NIFTY 50" now={Date.parse('2026-10-30T03:01:00Z')} />);
    expect(text(html)).toContain('last close');
    expect(text(html)).not.toContain('LAST_CLOSE');
  });

  it('renders Market context agreement codes in sentence case', () => {
    expect(marketContextStatusText('ALIGNED')).toBe('Aligned');
    expect(marketContextStatusText('CONFLICTING')).toBe('Conflicting');
    expect(marketContextStatusText('NEUTRAL')).toBe('Neutral');
    expect(marketContextStatusText('STALE')).toBe('Stale');
  });

  it('renders NIFTY drawer source and age codes in words', () => {
    expect(niftyFactRows([['Market data', 'KITE_CLOSED', 'calm']])[0].value).toBe('Kite, last values at the close');
    expect(niftyAgeText({text: '12 min', closed: false, stale: true})).toBe('12 min old · Stale');
  });
});
