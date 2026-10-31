// T-2507 (design 8.1 Readiness) / T-2509 W: the readiness answer is computed ONCE, on the server
// (core/ideas/header_facts.py; its per-check rules are tested in core/ideas/tests/test_t2509_header_facts.py). The web only
// reads it: lib/readiness.js turns the served header.readiness into the chip's words and tone, and System › Health shows
// each served item with its level and words as served and its fix. Each test fails on the old code: the web computed its
// own checks (lib/readiness.js banCheck, calendarCheck, dataCheck ...) and read only `causes` and a {word, tone} block the
// server never sent. SIMULATED served bodies.
import {describe, expect, it} from 'vitest';
import {headerReadiness, kiteItem, readinessItems, readinessWords} from '../lib/readiness.js';
import {HEALTH_AREAS, healthAreas, healthSummary} from '../components/system/health-summary.js';
import {SERVED_IDS, servedItem, servedReadiness} from './support/served-readiness.js';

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
  // T-2532: the row's state is the server's short glance; its words are the sentence (the drawer and the tooltip)
  it('the nine served items, their glance as the state and their words as the sentence', () => {
    const s = healthSummary({board: board(servedReadiness())});
    const all = byId(s.items);
    for (const id of SERVED_IDS) expect(all[id], id).toBeTruthy();
    expect(all.kite).toMatchObject({level: 'info', state: 'OK until 06:00', text: 'Kite OK until 06:00', todo: null, action: null});
    expect(all.ban).toMatchObject({state: '3 names', text: 'Ban list loaded (3 names)'});
    expect('risk' in all).toBe(false);   // no web-only checks: the cash read is the server's `cash` item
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
  it('T-2532: a served item without a glance (an older server) shows its level word, never the sentence', () => {
    const s = healthSummary({board: board(servedReadiness({kite: {level: 'act', words: 'Kite login needed: the token has expired', glance: undefined},
      ban: {glance: undefined}}))});
    expect(byId(s.items).kite).toMatchObject({state: 'Act now', text: 'Kite login needed: the token has expired'});
    expect(byId(s.items).ban).toMatchObject({state: 'Fine', text: 'Ban list loaded (3 names)'});
  });
  it('an older board with no readiness block: one "Not checked" item, watch, never fine', () => {
    const s = healthSummary({board: board(undefined)});
    expect(byId(s.items).readiness).toMatchObject({level: 'unknown', state: 'Not checked', urgency: 'watch'});
    expect(s.items.some(x => x.id === 'kite')).toBe(false);
  });
});

// T-2514: the checks T-2509 W dropped from Health are server items again (rules: test_t2509_header_facts.py). Old code:
// Health had no market, cash or rec item, dropped the served `lines`, and lib/readiness.js had no kiteItem reader.
describe('T-2514 the restored server items on Health', () => {
  it('market data and the cash read sit in Trading readiness, the recorder in Automation', () => {
    const areas = Object.fromEntries(HEALTH_AREAS.map(a => [a.id, a.items]));
    expect(areas.trading).toEqual(expect.arrayContaining(['market', 'cash']));
    expect(areas.automation).toEqual(expect.arrayContaining(['rec']));
    const shown = Object.fromEntries(healthAreas(healthSummary({board: board(servedReadiness())})).map(a => [a.id, a.items.map(x => x.id)]));
    expect(shown.trading).toEqual(['kite', 'ban', 'cal', 'data', 'market', 'cash']);
    expect(shown.automation).toEqual(['jobs', 'services', 'rec']);
  });
  it.each([
    ['cash', 'Not read yet today: Kite cash and lots not available on idea cards', 'Not read', {kind: 'login', label: 'Log in on Kite'}, /Log in to Kite/],
    ['rec', 'Stopped: Last poll 200 s ago (one poll a minute) · no timing evidence for the evening review; nothing else is affected', 'Stopped',
      {kind: 'link', href: '/system?view=services', label: 'Open Services and jobs'}, /OPERATIONS\.md section 7a/],
    ['market', 'Late: last update 6 min ago, it should be within 3 min', 'Late · 6 min',
      {kind: 'link', href: '/system?view=services', label: 'Open Services and jobs'}, /Services and jobs/],
  ])('%s to fix: its served glance and words, and its fix in the drawer', (id, words, glance, action, todo) => {
    const s = healthSummary({board: board(servedReadiness({[id]: {level: 'act', words, glance}}))});
    expect(byId(s.items)[id]).toMatchObject({urgency: 'act', state: glance, text: words, action});
    expect(byId(s.items)[id].todo).toMatch(todo);
    expect(readinessWords(servedReadiness({[id]: {level: 'act', words}})).word).toMatch(/^1 to fix: /);
  });
  it('the served detail lines reach the drawer (ban fetch attempts, coming expiries, a special session MIS time)', () => {
    const lines = ['08:05 timer: FAILED (ReadTimeout after 1 attempt(s))', 'no fetch attempt recorded since the previous evening'];
    const s = healthSummary({board: board(servedReadiness({ban: {level: 'act', words: 'Ban list missing: stock-option ideas are held · next automatic try 16:30', lines},
      cal: {lines: ['NIFTY weekly Tue 3 Nov · 3 trading days counting today and the expiry day']}}))});
    expect(byId(s.items).ban.lines).toEqual(lines);
    expect(byId(s.items).cal.lines).toEqual(['NIFTY weekly Tue 3 Nov · 3 trading days counting today and the expiry day']);
    expect(readinessItems({items: [servedItem('ban', {lines: ['a', 3, null]})]})[0].lines).toEqual(['a']);
  });
  it('the dev PC: the server says "no Kite login, by design" as information, never a fix', () => {
    const dev = servedReadiness({kite: {state: 'dev', machine: 'dev', words: 'Dev PC: no Kite login, by design', glance: 'Dev PC', valid_until: undefined}});
    expect(readinessWords(dev)).toMatchObject({state: 'ready', word: 'Ready'});
    expect(byId(healthSummary({board: board(dev)}).items).kite).toMatchObject({urgency: 'info', state: 'Dev PC', text: 'Dev PC: no Kite login, by design', action: null});
  });
  it('kiteItem reads the one Kite reading from a board header or its lean view; none served is null', () => {
    expect(kiteItem({readiness: servedReadiness()})).toMatchObject({id: 'kite', state: 'connected'});
    expect(kiteItem({})).toBeNull();
    expect(kiteItem(null)).toBeNull();
  });
});
