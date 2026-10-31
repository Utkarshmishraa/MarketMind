// T-2507 (design 8.1 Readiness) / T-2509 W: the readiness answer is computed ONCE, on the server
// (mia/ideas/header_facts.py; its per-check rules are tested in mia/ideas/tests/test_t2509_header_facts.py). The web only
// reads it: lib/readiness.js turns the served header.readiness into the chip's words and tone, and System › Health shows
// each served item with its level and words as served and its fix. Each test fails on the old code: the web computed its
// own checks (lib/readiness.js banCheck, calendarCheck, dataCheck ...) and read only `causes` and a {word, tone} block the
// server never sent. SIMULATED served bodies.
import {describe, expect, it} from 'vitest';
import {headerReadiness, readinessItems, readinessWords} from '../lib/readiness.js';
import {healthSummary} from '../components/system/health-summary.js';
import {servedItem, servedReadiness} from './support/served-readiness.js';

const byId = items => Object.fromEntries(items.map(x => [x.id, x]));
const board = readiness => ({schema: 'mm.operations_board.v1', header: readiness === undefined ? {} : {readiness}, cards: []});

describe('the one verdict, read from the server (lib/readiness.js readinessWords)', () => {
  it('READY with nothing to watch is "Ready"; a watch item keeps Ready and names it', () => {
    expect(readinessWords(servedReadiness())).toMatchObject({state: 'ready', word: 'Ready', tone: 'ok', count: 0, watch: 0});
    const w = readinessWords(servedReadiness({jobs: {level: 'watch', words: 'A nightly job failed'}}));
    expect(w).toMatchObject({state: 'ready', word: 'Ready · 1 to watch', tone: 'act'});
    expect(w.title).toContain('A nightly job failed');
  });
  it('FIX names the served worst item by its title and counts the rest; the reason is the tooltip', () => {
    const v = readinessWords(servedReadiness({kite: {level: 'act', words: 'Kite login needed: the token has expired'},
      ban: {level: 'act', words: 'Ban list missing: stock-option ideas are held'}}));
    expect(v).toMatchObject({state: 'fix', word: '2 to fix: Kite login +1', tone: 'crit', count: 2});
    expect(v.title).toBe('To fix: Kite login needed: the token has expired. Opens System › Health.');
  });
  it('a board without header.readiness (an older server during a deploy) is "Not checked", never a verdict of its own', () => {
    for (const served of [undefined, null, {}, {state: 'MAYBE'}]) {
      expect(readinessWords(served)).toMatchObject({state: 'unknown', word: 'Not checked', tone: 'act'});
    }
    expect(readinessWords(undefined).title).toMatch(/did not send its readiness answer/);
  });
  it('the header chip: pending, unreadable, a failed refresh keeps the last answer as last known', () => {
    expect(headerReadiness(null, {pending: true})).toMatchObject({state: 'pending', word: 'Checking…'});
    expect(headerReadiness(null, {failed: true})).toMatchObject({state: 'unknown', word: 'Ready: not known', tone: 'act'});
    const lean = {header: {readiness: servedReadiness()}};
    expect(headerReadiness(lean)).toMatchObject({word: 'Ready', tone: 'ok'});
    const stale = headerReadiness(lean, {failed: true});
    expect(stale).toMatchObject({stale: true, tone: 'act'});
    expect(stale.title).toMatch(/^Last known status \(the latest check failed\)/);
  });
  it('items keep their served level; an unknown level is watch, never fine', () => {
    const items = readinessItems({items: [servedItem('ban', {level: 'act'}), servedItem('cal', {level: 'weird'})]});
    expect(items.map(i => [i.id, i.level])).toEqual([['ban', 'act'], ['cal', 'watch']]);
  });
});

describe('System › Health shows the served items as they are, each with its fix', () => {
  it('the six served items, their words as the state, the Kite expiry as the age', () => {
    const s = healthSummary({board: board(servedReadiness())});
    const all = byId(s.items);
    for (const id of ['kite', 'ban', 'cal', 'data', 'services', 'jobs']) expect(all[id], id).toBeTruthy();
    expect(all.kite).toMatchObject({level: 'info', state: 'Kite OK until 06:00', meta: 'until 06:00', todo: null, action: null});
    expect(all.ban.state).toBe('Ban list loaded (3 names)');
    expect(['risk', 'rec', 'market'].some(id => id in all)).toBe(false);   // no web-only checks
  });
  it('an act item: the Kite login, the ban-list fixes, or the tab of its fix_href', () => {
    const s = healthSummary({board: board(servedReadiness({kite: {level: 'act', words: 'Kite login needed: the token has expired'},
      ban: {level: 'act', words: 'Ban list missing: stock-option ideas are held'}, cal: {level: 'act', words: 'Session calendar not verified for today: no new alerts'}}))});
    const all = byId(s.items);
    expect(all.kite.action).toEqual({kind: 'login', label: 'Log in on Kite'});
    expect(all.ban.action).toEqual({kind: 'ban', label: 'Fix the ban list'});
    expect(all.cal.action).toEqual({kind: 'link', href: '/system?view=services', label: 'Open Services and jobs'});
    expect(s.items.slice(0, 3).map(x => x.id)).toEqual(['kite', 'ban', 'cal']);   // act now first
  });
  it('an older board with no readiness block: one "Not checked" item, watch, never fine', () => {
    const s = healthSummary({board: board(undefined)});
    expect(byId(s.items).readiness).toMatchObject({level: 'unknown', state: 'Not checked', urgency: 'watch'});
    expect(s.items.some(x => x.id === 'kite')).toBe(false);
  });
});
