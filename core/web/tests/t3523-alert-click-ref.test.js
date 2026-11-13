// T-3523: the web sends a client_ref on alert ack / snooze, one per click and the same on a retry, so the server's
// idempotency key (migration 11, T-3503) writes one row per click. SIMULATED server (the T-3503 rule: a second
// (alert, action, client_ref) row is not written and the answer says replayed); no network, no pixels.
import {describe, expect, it} from 'vitest';
import {ACK_PATH, SNOOZE_PATH, ackBody, newClientRef, postClick, snoozeBody} from '../components/alerts-global/model.js';

const item = {id: 'A-EE', source: 'alert', severity: 'warn', event: 'EARLY_EXIT_WARNING', symbol: 'NIFTY 24500 CE'};

/** A fake ideas server: records (key, action, client_ref) once; the first ``lose`` requests are recorded but the answer
 *  is lost on the way back (the browser sees a network error), the next ``fail5xx`` answer 503 without recording. */
function fakeServer({lose = 0, fail5xx = 0} = {}) {
  const rows = new Set();
  const seen = [];
  const fetchFn = async (url, init) => {
    const body = JSON.parse(init.body);
    seen.push(body);
    if (fail5xx > 0) { fail5xx -= 1; return {ok: false, status: 503, json: async () => ({})}; }
    const action = url.endsWith(SNOOZE_PATH) ? 'SNOOZE' : 'ACK';
    const id = `${body.key}|${action}|${body.client_ref}`;
    const replayed = Boolean(body.client_ref) && rows.has(id);
    if (!replayed) rows.add(id);
    if (lose > 0) { lose -= 1; throw new TypeError('Failed to fetch'); }
    return {ok: true, status: 200, json: async () => ({ok: true, ack: {key: body.key, ...(replayed ? {replayed: true} : {})}})};
  };
  return {fetchFn, rows, seen};
}

describe('T-3523 one client_ref per click', () => {
  it('ack and snooze bodies carry the click reference', () => {
    expect(ackBody(item, 'ref-1')).toMatchObject({key: 'A-EE', client_ref: 'ref-1'});
    expect(snoozeBody(item, 15, 'ref-2')).toMatchObject({key: 'A-EE', minutes: 15, client_ref: 'ref-2'});
  });

  it('two clicks get two references', () => {
    const a = newClientRef(), b = newClientRef();
    expect(a).toBeTruthy();
    expect(a).not.toBe(b);
    expect(newClientRef(null)).toMatch(/^c-/);   // no crypto.randomUUID: still a reference
  });

  it('a retried ack sends the same reference and the server answers replayed: one row', async () => {
    const server = fakeServer({lose: 1});
    const res = await postClick(server.fetchFn, ACK_PATH, ackBody(item, newClientRef()));
    expect(server.seen).toHaveLength(2);
    expect(server.seen[0].client_ref).toBeTruthy();
    expect(server.seen[1].client_ref).toBe(server.seen[0].client_ref);
    expect((await res.json()).ack.replayed).toBe(true);
    expect(server.rows.size).toBe(1);
  });

  it('a snooze retried after a 503 keeps its reference; a 4xx is final', async () => {
    const server = fakeServer({fail5xx: 1});
    const res = await postClick(server.fetchFn, SNOOZE_PATH, snoozeBody(item, 5, 'ref-s'));
    expect(res.status).toBe(200);
    expect(server.seen.map((b) => b.client_ref)).toEqual(['ref-s', 'ref-s']);
    let calls = 0;
    const refused = await postClick(async () => { calls += 1; return {ok: false, status: 409}; }, SNOOZE_PATH, snoozeBody(item, 5, 'r'));
    expect([refused.status, calls]).toEqual([409, 1]);
  });

  it('every try lost: null, never more than the tries asked for', async () => {
    let calls = 0;
    expect(await postClick(async () => { calls += 1; throw new TypeError('offline'); }, ACK_PATH, ackBody(item, 'r'))).toBeNull();
    expect(calls).toBe(2);
  });
});
