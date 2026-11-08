// R11-14 (T-2709): the stock research drawer and the Backtest family detail build rupees with the one money format
// (lib/ui-core/money.js), never by hand.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/components/backtesting/ResearchLoop', () => ({useResearchLoopCard: () => null}));
const {DrawerBody} = await import('../components/dashboard/ResearchDrawer.jsx');

const files = ['../components/dashboard/ResearchDrawer.jsx', '../components/backtesting/FamilyDetail.jsx', '../components/backtesting/view-model.js'];

describe('R11-14 one money format in the research drawer and the Backtest family detail', () => {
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
});
