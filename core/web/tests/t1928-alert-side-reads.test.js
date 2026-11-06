// T-1928 (probe 30 Oct, every page): after its alerts read the shell reads the acknowledgements. T-3092 (owner decision 6 Nov
// 2026): the day's sound policy is deleted, so the shell makes no day-policy read any more.
import {describe, expect, it} from 'vitest';
import {startSideReads} from '../components/alerts-global/useGlobalAlerts.js';
import {ACKS_PATH} from '../components/alerts-global/model.js';

describe('T-1928 the shell reads the acknowledgements after the alerts', () => {
  it('asks for the alert keys, and only those; no day-policy read', async () => {
    const calls = [];
    const side = startSideReads({base: '/o', ids: ['K1', 'K 2']}, (url) => { calls.push(url); return Promise.resolve({acks: []}); });
    expect(calls).toEqual([`/o${ACKS_PATH}?keys=K1%2CK%202`]);
    expect(await side.acks).toEqual({acks: []});
  });
  it('no alert keys: no read', () => {
    const calls = [];
    expect(startSideReads({base: '/o', ids: []}, (url) => { calls.push(url); return Promise.resolve(null); }).acks).toBeNull();
    expect(calls).toEqual([]);
  });
});
