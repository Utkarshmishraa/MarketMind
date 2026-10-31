import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {readFileSync, existsSync} from 'node:fs';
import StockAnalysisModal from '../components/StockAnalysisModal.jsx';

// Settled analysis read with no candle data; the Charts link must still be usable.
vi.mock('react', async () => {
  const react = await vi.importActual('react');
  return {...react, useState: initial => react.useState(initial === true ? false : initial)};
});
vi.mock('../components/StockDecisionPanel.jsx', () => ({default: () => <div>Decision panel retained</div>}));

describe('Holdings sends chart work to Charts', () => {
  it('links the selected symbol even when analysis has no candles, keeping the decision panel', () => {
    const html = renderToStaticMarkup(<StockAnalysisModal symbol="M&M" onClose={() => {}} />);
    expect(html).toContain('href="/chart?symbol=M%26M"');
    expect(html).toContain('Open M&amp;M in Charts ›');
    expect(html).toContain('Decision panel retained');
    expect(html).not.toContain('<canvas');
  });
  it('retires both duplicate chart implementations and their modal imports', () => {
    const source = readFileSync(new URL('../components/StockAnalysisModal.jsx', import.meta.url), 'utf8');
    expect(source).not.toMatch(/CandleChart|IndicatorChart|RSIPanel|MACDPanel|VolumePanel/);
    for (const name of ['CandleChart', 'IndicatorChart']) {
      expect(existsSync(new URL(`../components/holdings/${name}.jsx`, import.meta.url))).toBe(false);
    }
  });
});
