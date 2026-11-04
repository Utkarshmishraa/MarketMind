// T-2425: an outside call pasted by mistake is withdrawn (never deleted) and the paper list keeps it labelled. Part 9
// (owner 4 Nov 2026): the Desk watchlist card that sent the withdraw mark is removed. SIMULATED payloads; no network.
import {describe, expect, it} from 'vitest';
import {callCard} from '../components/paper-ledger/outside-calls.js';

describe('T-2425 withdraw an outside call', () => {
  it('the paper list keeps a withdrawn call, labelled, with no result tone', () => {
    const v = callCard({call_id: 'oc-9', summary: 'NIFTY 22750 CE', source: 'Telegram', called_at: '2026-11-02T10:20:00+05:30',
      withdrawn: true, waiting: 'withdrawn (pasted by mistake): kept in the history, not followed and left out of every score',
      result: {outcome: 'STOP_FIRST', status: 'CLOSED', net_rupees_1_lot: -500, net_r: -1}});
    expect(v.title).toBe('NIFTY 22750 CE (withdrawn)');
    expect(Object.fromEntries(v.lines).Withdrawn).toMatch(/left out of every score/);
    expect(v.tone).toBeUndefined();
    expect(v.withdrawn).toBe(true);
  });
});
