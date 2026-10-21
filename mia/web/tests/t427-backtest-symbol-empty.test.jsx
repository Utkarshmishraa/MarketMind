// T-427 (dummy-data audit item 16): the Backtesting symbol box starts empty with a placeholder; no runs request is made
// until a symbol is typed. T-1227: the request goes through hooks/useBacktest, which is disabled for an empty symbol.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { backtestRunsQuery } from '../hooks/useBacktest';

const src = fs.readFileSync(path.join(__dirname, '..', 'components', 'ResearchWorkspace.jsx'), 'utf8');

describe('Backtesting symbol box', () => {
  it('starts empty with an e.g. placeholder', () => {
    expect(src).toMatch(/const \[symbol, setSymbol\] = useState\(''\)/);
    expect(src).not.toMatch(/useState\('RELIANCE'\)/);
    expect(src).toMatch(/placeholder="e\.g\. RELIANCE"/);
  });
  it('asks for no runs until a symbol is typed and says so', () => {
    expect(backtestRunsQuery('', 10).enabled).toBe(false);
    expect(backtestRunsQuery('   ', 10).enabled).toBe(false);
    const typed = backtestRunsQuery(' reliance ', 10);
    expect(typed.enabled).toBe(true);
    expect(typed.queryKey).toEqual(['next', '/api/backtest/runs', 'reliance', 10]);
    expect(src).toMatch(/Type a symbol to see its runs\./);
  });
});
