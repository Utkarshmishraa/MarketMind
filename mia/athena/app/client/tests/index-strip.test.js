import { describe, expect, it } from 'vitest';

import { stripVerdict } from '../components/dashboard/IndexStrip.jsx';

// T-213: SIMULATED Orchestrator /api/market/indices payloads.
const feed = (orchestrator, extra = {}) => ({ data: { source: 'KITE_CLOSED', indices: [], orchestrator }, error: '', ...extra });

describe('index strip verdict', () => {
  it('is live only for a VALID verdict with a source timestamp', () => {
    const verdict = stripVerdict(feed({ status: 'VALID', observed_at: '2026-10-05T04:00:00+00:00', label: 'Kite via MIA Insight data (KITE_LIVE)' }));
    expect(verdict.live).toBe(true);
    expect(verdict.statusText).toBe('Live');
    expect(verdict.label).toBe('Kite via MIA Insight data (KITE_LIVE)');
  });

  it('never calls a live label without a timestamp live', () => {
    const verdict = stripVerdict(feed({ status: 'VALID', observed_at: null }, { data: { source: 'NSE_LIVE', indices: [] } }));
    expect(verdict.stale).toBe(true);
    expect(verdict.asOf).toBe('Not supplied by source');
  });

  it('shows a closed-market verdict with its date', () => {
    const verdict = stripVerdict(feed({ status: 'DELAYED', observed_at: '2026-10-01T10:00:00+00:00', note: 'Market closed: last session\'s values' }));
    expect(verdict.stale).toBe(true);
    expect(verdict.statusText).toBe('Not live (DELAYED)');
    expect(verdict.asOf).toContain('Oct');
    expect(verdict.note).toContain('Market closed');
  });

  it('marks the kept values stale when a refresh fails and names the reason', () => {
    const verdict = stripVerdict(feed({ status: 'VALID', observed_at: '2026-10-05T04:00:00+00:00' }, { error: 'Kite session expired: log in again from MIA Settings' }));
    expect(verdict.live).toBe(false);
    expect(verdict.statusText).toBe('Not live (refresh failed)');
    expect(verdict.note).toContain('Kite session expired');
  });

  it('labels an upstream source as unverified when the Orchestrator gave no verdict', () => {
    const verdict = stripVerdict({ data: { source: 'NSE_LIVE', indices: [] }, error: '' });
    expect(verdict.label).toBe('Insight (NSE_LIVE, unverified)');
    expect(verdict.statusText).toBe('Not live (UNVERIFIED)');
  });
});
