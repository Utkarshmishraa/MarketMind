// T-427 (dummy-data audit item 16): the Backtesting symbol box starts empty with a placeholder; no runs request is made
// until a symbol is typed.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const src = fs.readFileSync(path.join(__dirname, '..', 'components', 'ResearchWorkspace.jsx'), 'utf8');

describe('Backtesting symbol box', () => {
  it('starts empty with an e.g. placeholder', () => {
    expect(src).toMatch(/const \[symbol, setSymbol\] = useState\(''\)/);
    expect(src).not.toMatch(/useState\('RELIANCE'\)/);
    expect(src).toMatch(/placeholder="e\.g\. RELIANCE"/);
  });
  it('asks for no runs until a symbol is typed and says so', () => {
    expect(src).toMatch(/if \(!symbol\.trim\(\)\) \{ setHistoryLoading\(false\); setHistoryError\(''\); return undefined; \}/);
    expect(src).toMatch(/Type a symbol to see its runs\./);
  });
});
