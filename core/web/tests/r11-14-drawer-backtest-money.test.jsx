// R11-14 (T-2709): the stock research drawer and the Backtest range bar build rupees with the one money format
// (lib/ui-core/money.js), never by hand.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/hooks/useBacktest', () => ({useBacktestFamilies: () => ({data: undefined, isError: false, isPending: true})}));
vi.mock('@/components/backtesting/ResearchLoop', () => ({useResearchLoopCard: () => null}));
const {DrawerBody} = await import('../components/dashboard/ResearchDrawer.jsx');
const {RangeBar} = await import('../components/backtesting/BacktestScreens.jsx');

const files = ['../components/dashboard/ResearchDrawer.jsx', '../components/backtesting/BacktestScreens.jsx'];

describe('R11-14 one money format in the research drawer and the Backtest range bar', () => {
  for (const file of files) {
    it(`${file} has no hand-built rupee`, () => {
      const src = fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8');
      expect(src).not.toMatch(/₹\$\{/);
      expect(src).not.toMatch(/toLocaleString\('en-IN'\)/);
    });
  }
  it('the drawer price reads as before', () => {
    const item = {currentPrice: 1234.5, quoteStatus: 'VALID', quoteTimestamp: null};
    const html = renderToStaticMarkup(<DrawerBody symbol="BEL" item={item} indexName="NIFTY 50" now={Date.parse('2026-11-04T09:45:00Z')} research={null} error="" />);
    expect(html).toContain('₹1,234.50');
  });
  it('the range bar label signs each figure with the true minus', () => {
    const row = {low: -1250.4, high: 40, points: [{id: 'a', label: 'long run', v: -1250.4}, {id: 'b', label: 'last 20', v: 40}]};
    const html = renderToStaticMarkup(<RangeBar row={row} max={2000} />);
    expect(html).toContain('Range: long run −₹1,250 · last 20 +₹40');
  });
});
