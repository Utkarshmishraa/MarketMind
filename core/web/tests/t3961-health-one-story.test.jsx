// T-3961: System › Health contradicted itself: the Ready to trade tile said 'Ready · every stage ready' while Trading
// readiness listed 'Market data: Collection gap', and the Services tile said '7 of 7 all up' beside the Services card's
// '6 of 7 fine'. REOPENED 19 Nov 2026 (live, in session): the tile said 'Ready · every stage ready' beside the card
// 'Safe to trade? Yes, with care' and 'Needs fixing: Backups 1 failed'. Root cause: two rules (the tile read the stages
// and the Trading readiness items; the card read every act-now item and the server's readiness verdict too). Now ONE
// verdict (health-summary.js healthVerdict) is worded by the Safe to trade card, the tile and the Session stages card.
// SIMULATED bodies; behaviour only. Fails on the old code: with a failed backup the tile said 'Ready'.
import {describe, expect, it} from 'vitest';
import {healthKpis, healthVerdict, servicesFigure} from '../components/system/health-summary';
import {serviceCards, serviceFine} from '../components/system/system-screens';
import {safeVerdict} from '../components/system/safe-verdict';
import {stagesCard} from '../components/system/ReadinessCards';

const STAGES = {body: {as_of: '2026-11-17T06:10:00+00:00', overall: {ready: true, words: 'Every stage is ready.'},
  stages: [{id: 'services', title: 'Services started', ok: true, glance: 'up'}]}};
const fine = (id, short) => ({id, short, title: short, level: 'info', urgency: 'info', state: 'Fine'});
const BOARD = {header: {readiness: {state: 'READY', count: 0, watch_count: 0, items: []}}};
const withItems = (...changed) => ({board: BOARD, items: [fine('kite', 'Kite login'), fine('market', 'Market data'), fine('services', 'Services'),
  fine('jobs', 'Jobs'), fine('backups', 'Backups')].map(x => changed.find(c => c.id === x.id) || x)});
const GAP = {id: 'market', short: 'Market data', title: 'Market data', level: 'watch', urgency: 'watch', state: 'Collection gap'};
const BACKUP = {id: 'backups', short: 'Backups', title: 'Backups', level: 'act', urgency: 'act', state: '1 failed'};
const KITE_OUT = {id: 'kite', short: 'Kite login', title: 'Kite login', level: 'act', urgency: 'act', state: 'Logged out'};
const tileOf = (summary, stages = STAGES) => healthKpis(summary, true, stages).find((k) => k.id === 'ready');
// the tile's and the card's words for each state of the one verdict
const PAIRS = {yes: ['Ready', 'Yes'], care: ['Ready, with care', 'Yes, with care'], no: ['Not ready', 'No: fix first'],
  unknown: ['Not checked', 'Not known: check before you trade']};

describe('System Health tells one story', () => {
  it('a Collection gap in Trading readiness makes the Ready tile "Ready, with care", naming it', () => {
    const summary = withItems(GAP);
    expect(healthVerdict(summary, STAGES.body).names).toEqual([{name: 'Market data', state: 'Collection gap'}]);
    const ready = tileOf(summary);
    expect(ready.value).toBe('Ready, with care');
    expect(ready.change).toBe('Market data');
    expect(ready.state).toBe('act');
    expect(ready.help).toContain('Collection gap');
    expect(ready.asOf).toBe(STAGES.body.as_of);
  });
  it('a failed backup (Needs fixing) is the same "with care" on the tile, the stages card and the Safe to trade card', () => {
    const summary = withItems(BACKUP);
    const tile = tileOf(summary);
    expect(tile.value).toBe('Ready, with care');   // old: 'Ready', 'every stage ready'
    expect(tile.change).toBe('Backups');
    expect(tile.help).toContain('Backups (1 failed)');
    expect(safeVerdict(summary, STAGES.body).word).toBe('Yes, with care');
    expect(stagesCard(STAGES, summary).verdict.value).toBe(tile.value);
  });
  it('every state of the one verdict is said by the tile, the stages card and the Safe to trade card together', () => {
    const blocked = act => ({body: {...STAGES.body, overall: {ready: false, blocked_by: 'stream', level: act ? 'act' : 'watch', words: 'Market data stream: not connected'},
      stages: [{id: 'stream', title: 'Market data stream', ok: false, level: act ? 'act' : 'watch', glance: 'Not connected', words: 'The stream is not connected.'}]}});
    const cases = [
      ['yes', withItems(), STAGES], ['care', withItems(GAP), STAGES], ['care', withItems(BACKUP), STAGES], ['care', withItems(), blocked(false)],
      ['no', withItems(KITE_OUT), STAGES], ['no', withItems(), blocked(true)],
      ['no', {...withItems(), board: {header: {readiness: {state: 'FIX', count: 1, items: []}}}}, STAGES],
      ['unknown', {...withItems(), board: {}}, STAGES],
    ];
    for (const [state, summary, stages] of cases) {
      expect(healthVerdict(summary, stages.body).state).toBe(state);
      const [tileWord, cardWord] = PAIRS[state];
      expect(tileOf(summary, stages).value, state).toBe(tileWord);
      expect(stagesCard(stages, summary).verdict.value, state).toBe(tileWord);
      expect(safeVerdict(summary, stages.body).word, state).toBe(cardWord);
    }
    // a stage that is not ready is named on the tile, as it is the card's first reason
    expect(tileOf(withItems(), blocked(true)).change).toBe('Market data stream');
    expect(safeVerdict(withItems(), blocked(true).body).reasons[0].text).toBe('Market data stream: Not connected');
  });
  it('with every item fine it stays "Ready"', () => {
    expect(tileOf(withItems())).toMatchObject({value: 'Ready', change: 'every stage ready', state: 'ok'});
  });
  it('a service answering with a warning is up but "to check", never "all up"', () => {
    const cards = ['ideas', 'broker', 'trades', 'market-data', 'collector', 'web'].map((id) => ({id, health: 'OK'}));
    expect(servicesFigure({cards: [...cards, {id: 'jobs', health: 'WARN'}]})).toEqual({value: '7 of 7', change: '1 to check'});
    expect(servicesFigure({cards: [...cards, {id: 'jobs', health: 'OK'}]}).change).toBe('all up');
  });
  it('T-4227: the tile counts every service the Services card flags (slowing, restarting often), by the same rule', () => {
    const board = {cards: [{id: 'ideas', health: 'OK', degrading: true}, {id: 'broker', health: 'OK', stack_restarts_24h: 9},
      {id: 'jobs', health: 'OK'}]};
    const fine = serviceCards(board).filter(serviceFine).length;
    expect(fine).toBe(1);
    expect(servicesFigure(board)).toEqual({value: '3 of 3', change: `${3 - fine} to check`});
  });
});
