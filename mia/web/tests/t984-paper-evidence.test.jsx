import {afterEach, describe, expect, it, vi} from 'vitest';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import PaperEvidence from '../components/backtesting/PaperEvidence.jsx';
import {paperEvidenceView} from '../components/backtesting/paper-evidence-model.js';
import {paperLedgerQuery} from '../hooks/usePaperLedger.ts';
import {QUERY_KEYS} from '../hooks/query-core.ts';

const stamp = value => `IST ${value}`;
const CELL = {family: 'STAGED_BREAKOUT', rule_version: 'r3', gate_verdict: 'PASS', split: 'HOLDOUT',
  status: 'OK', n: 40, hits: 25, min_n: 30, hit_rate: 0.625, hit_rate_ci: [0.47, 0.76], ci_level: 0.95,
  expectancy_r: {n: 35, mean: 0.24}};

function markup(live, replay) {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, staleTime: Infinity}}});
  client.setQueryData(QUERY_KEYS.paperLedger('LIVE'), live);
  client.setQueryData(QUERY_KEYS.paperLedger('REPLAY'), replay);
  return renderToStaticMarkup(createElement(QueryClientProvider, {client}, createElement(PaperEvidence)));
}

afterEach(() => vi.restoreAllMocks());

describe('T-984 paper evidence mapping and shared queries', () => {
  it('maps a missing response, an unavailable response, and an empty ledger honestly', () => {
    expect(paperEvidenceView(null, stamp)).toBeNull();
    expect(paperEvidenceView({status: 'UNAVAILABLE', reason: 'no replay run'}, stamp)).toMatchObject({state: 'UNAVAILABLE', reason: 'no replay run'});
    expect(paperEvidenceView({status: 'OK', cells: []}, stamp)).toMatchObject({state: 'AVAILABLE', asOf: 'as-of time UNAVAILABLE', rows: []});
    expect(paperEvidenceView({status: 'OK', freshness: {stale: true}, cells: []}, stamp).stale).toBe(true);
  });

  it('formats only the score values returned by the ledger and preserves its build time', () => {
    expect(paperEvidenceView({status: 'OK', kind: 'LIVE', live_rows: 198, min_n: 30,
      runs: [{built_at: '2026-10-21T17:00:00+05:30'}], cells: [CELL]}, stamp)).toMatchObject({
      state: 'AVAILABLE', asOf: 'IST 2026-10-21T17:00:00+05:30', liveRows: 198, minimumSample: 30,
      rows: [{family: 'STAGED_BREAKOUT', sample: '25 of 40 hits', result: '63% hit rate', expectancy: '0.24 R after costs'}],
    });
    expect(paperEvidenceView({status: 'OK', cells: [{...CELL, status: 'INSUFFICIENT_SAMPLE', n: 4, hits: 2}]}, stamp).rows[0])
      .toMatchObject({result: 'Too few trades to judge (4 of 30)', expectancy: 'UNAVAILABLE: insufficient sample or no expectancy returned'});
  });

  it('shares one endpoint query per source and pauses polling in hidden tabs', () => {
    const live = paperLedgerQuery('LIVE'), replay = paperLedgerQuery('REPLAY');
    expect(live.queryKey).toEqual(['orchestrator', '/api/orchestrator/paper-ledger', 'LIVE']);
    expect(replay.queryKey).toEqual(['orchestrator', '/api/orchestrator/paper-ledger', 'REPLAY']);
    expect(live.refetchInterval).toBe(30_000);
    expect(live.refetchIntervalInBackground).toBe(false);
    expect(live.queryFn).toBeTypeOf('function');
  });

  it('renders LIVE paper scores and REPLAY studies from the same hook cache', () => {
    const live = {status: 'OK', live_rows: 198, min_n: 30, runs: [{built_at: '2026-10-21T17:00:00Z'}], cells: [CELL]};
    const replay = {status: 'OK', runs: [{built_at: '2026-10-21T17:30:00Z'}], cells: [{...CELL, family: 'REPLAY_BREAKOUT'}]};
    const html = markup(live, replay);
    expect(html).toContain('LIVE paper scores');
    expect(html).toContain('REPLAY studies');
    expect(html).toContain('25 of 40 hits');
    expect(html).toContain('GET /api/orchestrator/paper-ledger?kind=LIVE');
    expect(html).toContain('GET /api/orchestrator/paper-ledger?kind=REPLAY');
    expect(html).toContain('Open paper ledger details');
  });
});
