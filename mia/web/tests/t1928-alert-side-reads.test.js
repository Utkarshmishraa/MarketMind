// T-1928 (probe 30 Oct, every page): after its alerts read the shell read the acknowledgements and only then the day's
// sound policy, so a page load ended with three reads in a row (monitor view=alerts -> alerts/acks -> desk/day-policy).
// The policy needs nothing from the acks answer: both start together once the alerts answered.
import {describe, expect, it} from 'vitest';
import {startSideReads} from '../components/alerts-global/useGlobalAlerts.js';
import {ACKS_PATH, DAY_POLICY_PATH} from '../components/alerts-global/model.js';

function heldReads() {
  const calls = [], waiting = [];
  const read = (url) => { calls.push(url); return new Promise((resolve) => waiting.push({url, resolve})); };
  return {calls, waiting, read};
}

describe('T-1928 the shell starts the acks and the day-policy reads together', () => {
  it('the day policy is asked while the acks read is still unanswered', async () => {
    const {calls, waiting, read} = heldReads();
    const side = startSideReads({base: '/o', ids: ['K1', 'K 2'], policy: true}, read);
    // both requests are out before either answered (old code: the policy read started only after the acks answer)
    expect(calls).toEqual([`/o${ACKS_PATH}?keys=K1%2CK%202`, `/o${DAY_POLICY_PATH}`]);
    waiting.find((w) => w.url.includes(DAY_POLICY_PATH)).resolve({sound: 'policy'});
    waiting.find((w) => w.url.includes(ACKS_PATH)).resolve({acks: [{key: 'K1', acked: true}]});
    expect(await side.policy).toEqual({sound: 'policy'});
    expect(await side.acks).toEqual({acks: [{key: 'K1', acked: true}]});
  });

  it('no alert keys: no acks read; policy not due: no policy read', () => {
    const {calls, read} = heldReads();
    expect(startSideReads({base: '/o', ids: [], policy: true}, read).acks).toBeNull();
    expect(calls).toEqual([`/o${DAY_POLICY_PATH}`]);
    const second = heldReads();
    expect(startSideReads({base: '/o', ids: ['K1'], policy: false}, second.read).policy).toBeNull();
    expect(second.calls).toEqual([`/o${ACKS_PATH}?keys=K1`]);
  });
});
