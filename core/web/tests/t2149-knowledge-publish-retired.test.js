// T-2149: the server's 'Publish MIA data to AIAD knowledge' job republished the read-only server news.db; AIAD owns
// knowledge (its news job, intake and the nightly knowledge refresh). The web keeps no publish call, status poll or key.
import { describe, expect, it } from 'vitest';
import * as apiClient from '../lib/api-client';
import * as backtest from '../components/backtesting/use-backtest-view';

describe('Research lab knowledge publish (retired)', () => {
  it('has no client call for the retired server publish or its status', () => {
    expect(apiClient).not.toHaveProperty('syncKnowledge');
    expect(apiClient).not.toHaveProperty('getKnowledgeSyncStatus');
  });
  it('has no publish hook, poll interval or query key', () => {
    expect(backtest).not.toHaveProperty('useKnowledgeSync');
    expect(backtest).not.toHaveProperty('PUBLISH_POLL_MS');
    expect(backtest.VIEW_KEY('families')).not.toContain('/api/knowledge/sync/status');
  });
  it('keeps no saved-run reads of the deleted daily engine (T-2452)', () => {
    expect(backtest).not.toHaveProperty('backtestRunsQuery');
    expect(backtest).not.toHaveProperty('useRunBacktest');
    expect(apiClient).not.toHaveProperty('runBacktest');
    expect(apiClient).not.toHaveProperty('getBacktestRuns');
  });
});
