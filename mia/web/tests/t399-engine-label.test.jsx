// T-470 (T-399 MF1, MF3): the Research lab result panel says what its engine cannot claim and names its data sources.
import { describe, expect, it, vi } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

// An explicit mock: a Proxy would also answer `then` and make the module look like a promise (the import never ends).
vi.mock('@/lib/api-client', () => ({
  backendFetch: async () => new Response('{}'), getBacktestRuns: async () => ({ runs: [] }), runBacktest: async () => ({}),
  syncKnowledge: async () => ({}), getKnowledgeSyncStatus: async () => ({}),
}));
const { ENGINE_LABEL } = await import('../components/ResearchWorkspace.jsx');

describe('Research lab engine label', () => {
  it('states daily, gross, no costs, no lots, no edge claim, and the data sources', () => {
    for (const part of ['Daily engine', 'gross % per trade', 'no costs, no lots', 'NO EDGE CLAIM POSSIBLE', 'Kite', 'yfinance']) {
      expect(ENGINE_LABEL).toContain(part);
    }
  });
  it('is rendered on every result', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'components', 'ResearchWorkspace.jsx'), 'utf8');
    expect(src).toMatch(/data-testid="engine-label">\{ENGINE_LABEL\}/);
  });
});
