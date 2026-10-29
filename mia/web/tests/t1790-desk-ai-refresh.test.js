// T-1790: the server answers Explain at once (its cached answer, keyed by the idea's evidence fingerprint, or
// 'pending' while one background generation runs). The desk polls 'pending' for that one card, and a row opened again
// after REFRESH_MS asks once more QUIETLY: the answer on screen stays until the new one arrives. Old code asked once per
// subject for the page's life, so a changed card kept its old explanation. SIMULATED answers, fixed clock, manual
// timers; no model, no network.
import {describe, expect, it} from 'vitest';
import AI from '../lib/desk-logic/desk-ai.js';

const ROW = {key: 'r-1', kind: 'idea', ideaId: 'i-1'};
const answer = text => ({available: true, text, provider: 'qwen via AIAD (local model)'});
const PENDING = {available: false, pending: true, retry_after_s: 5};

function harness(replies) {
  let t = Date.parse('2026-10-29T04:00:00Z');
  const timers = [];
  const urls = [];
  const core = AI.createCore({
    fetchJson: async url => { urls.push(url); return replies.shift(); },
    now: () => t, isCritical: () => false, onChange: () => {},
    setTimer: (fn, ms) => { timers.push({fn, at: t + ms}); return timers.length; },
  });
  const settle = () => new Promise(r => setImmediate(r));
  const advance = async ms => {
    t += ms;
    for (const timer of timers.splice(0).filter(x => x.at <= t)) timer.fn();
    await settle();
  };
  return {core, urls, settle, advance};
}

describe('Desk Explain: pending, then the answer; a changed card refreshes quietly', () => {
  it('polls pending for the one card and shows the answer with its provider', async () => {
    const h = harness([PENDING, answer('Why it fired: SIMULATED.')]);
    const subject = h.core.opened(ROW);
    await h.settle();
    expect(h.core.result(subject.key)).toMatchObject({status: 'loading', pending: true});
    await h.advance(5000);
    expect(h.core.result(subject.key)).toMatchObject({status: 'ok', text: 'Why it fired: SIMULATED.', provider: 'qwen via AIAD (local model)'});
    expect(h.urls).toHaveLength(2);
  });

  it('a row opened again after REFRESH_MS keeps the old answer on screen until the new one is written', async () => {
    const h = harness([answer('Stop 80.'), PENDING, answer('Stop 90.')]);
    const subject = h.core.opened(ROW);
    await h.settle();
    expect(h.core.result(subject.key).text).toBe('Stop 80.');
    h.core.opened(ROW);                               // within REFRESH_MS: no new request
    await h.settle();
    expect(h.urls).toHaveLength(1);
    await h.advance(AI.REFRESH_MS);
    h.core.opened(ROW);                               // opened again later: one quiet ask
    await h.settle();
    expect(h.urls).toHaveLength(2);
    expect(h.core.result(subject.key)).toMatchObject({status: 'ok', text: 'Stop 80.'});   // pending: old text stays
    await h.advance(5000);
    expect(h.core.result(subject.key)).toMatchObject({status: 'ok', text: 'Stop 90.'});
    expect(h.urls).toHaveLength(3);
  });

  it('a failed quiet refresh keeps the answer and does not pause the AI for the other rows', async () => {
    const h = harness([answer('Stop 80.'), {available: false, reason: 'AIAD unreachable'}]);
    const subject = h.core.opened(ROW);
    await h.settle();
    await h.advance(AI.REFRESH_MS);
    h.core.opened(ROW);
    await h.settle();
    expect(h.core.result(subject.key)).toMatchObject({status: 'ok', text: 'Stop 80.', refreshing: false});
    expect(h.core.unavailable()).toBe(null);
  });

  it('a refreshed answer is still checked by the wording guard', async () => {
    const h = harness([answer('Stop 80.'), answer('Take 2 lots here.')]);
    const subject = h.core.opened(ROW);
    await h.settle();
    await h.advance(AI.REFRESH_MS);
    h.core.opened(ROW);
    await h.settle();
    expect(h.core.result(subject.key).status).toBe('withheld');
  });
});
