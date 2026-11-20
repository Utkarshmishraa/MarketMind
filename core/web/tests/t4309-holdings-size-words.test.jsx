// T-4309 item 6 (live review 20 Nov 2026): the holdings table's Size column read '11th' and '2nd' with no meaning.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {HoldingsTable, sizeWords} from '../components/portfolio/holdings-cards.jsx';

describe('holdings Size column', () => {
  it('says what the rank ranks', () => {
    expect(sizeWords(11)).toBe('11th largest');
    expect(sizeWords(2)).toBe('2nd largest');
    expect(sizeWords(3)).toBe('3rd largest');
    expect(sizeWords(0)).toBe('—');
  });
  it('the table shows it', () => {
    const html = renderToStaticMarkup(<HoldingsTable rows={[{symbol: 'ABC', sizeRank: 2}]} showRupees={false} testid="t" />);
    expect(html.replace(/<[^>]+>/g, ' ')).toContain('2nd largest');
  });
});
