// T-2425: an outside call pasted by mistake is withdrawn with one click and a confirm; it is never deleted.
// Old code: the card's button said "Remove" with no confirm, a bought call could not be withdrawn, and the paper list
// showed a withdrawn call like any other (scored under its source). SIMULATED payloads; no network.
import {describe, expect, it, vi} from 'vitest';
import {STATE_WORDS, WITHDRAW_CONFIRM, actionConfirmed, watchCardView} from '../components/desk/outside-watchlist-model.js';
import {callCard, markCall} from '../components/paper-ledger/outside-calls.js';

const card = (over = {}) => ({call_id: 'oc-1', source: 'Liquide', state: 'WATCHING', contract: 'NIFTY 3 Nov 2026 22750 CE',
  summary: 'NIFTY 3 Nov 2026 22750 CE: buy above 219', called_at: '2026-11-02T10:20:00+05:30', price: null, ...over});

describe('T-2425 withdraw an outside call', () => {
  it('a watching or bought card offers Withdraw, which asks first', () => {
    for (const state of ['WATCHING', 'BOUGHT']) {
      const withdraw = watchCardView(card({state})).actions.find(a => a.mark === 'WITHDRAWN');
      expect(withdraw).toMatchObject({label: 'Withdraw', confirm: WITHDRAW_CONFIRM});   // old code: "Remove", no confirm
    }
    expect(WITHDRAW_CONFIRM).toMatch(/pasted by mistake/);
    expect(WITHDRAW_CONFIRM).toMatch(/stays in the history/);
    expect(watchCardView(card({state: 'WITHDRAWN'})).actions).toEqual([]);
    expect(STATE_WORDS.WITHDRAWN).toBe('Withdrawn');
  });

  it('nothing is sent when the trader says no; a yes sends the one append-only mark', async () => {
    const withdraw = watchCardView(card()).actions.find(a => a.mark === 'WITHDRAWN');
    const ask = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true);
    expect(actionConfirmed(withdraw, ask)).toBe(false);
    expect(actionConfirmed(withdraw, ask)).toBe(true);
    expect(ask).toHaveBeenCalledWith(WITHDRAW_CONFIRM);
    expect(actionConfirmed({mark: 'BOUGHT'}, () => false)).toBe(true);   // the other marks never ask
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({mark: 'WITHDRAWN'}), {status: 200, headers: {'content-type': 'application/json'}}));
    await markCall(fetcher, 'oc-1', 'WITHDRAWN');
    const [url, init] = fetcher.mock.calls[0];
    expect(String(url)).toMatch(/outside-calls\/oc-1\/mark$/);
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toMatchObject({mark: 'WITHDRAWN'});
  });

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
