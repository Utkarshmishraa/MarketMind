// T-3961: System › Health contradicted itself: the Ready to trade tile said 'Ready · every stage ready' while Trading
// readiness listed 'Market data: Collection gap', and the Services tile said '7 of 7 all up' beside the Services card's
// '6 of 7 fine'. The tile summaries now come from the same rows as the cards: a Trading readiness item that is not fine
// makes the verdict 'Ready, with care' on the tile and the Session stages card alike, a warning service is 'to check',
// and the tile carries the readiness time. SIMULATED bodies; behaviour only.
import {describe, expect, it} from 'vitest';
import {healthKpis, servicesFigure, tradingCautions} from '../components/system/health-summary';
import {stagesCard} from '../components/system/ReadinessCards';

const STAGES = {body: {as_of: '2026-11-17T06:10:00+00:00', overall: {ready: true, words: 'Every stage is ready.'},
  stages: [{id: 'services', title: 'Services started', ok: true, glance: 'up'}]}};
const fine = (id, short) => ({id, short, title: short, level: 'info', urgency: 'info', state: 'Fine'});
const SUMMARY = {board: {}, items: [fine('kite', 'Kite login'), {id: 'market', short: 'Market data', title: 'Market data', level: 'watch',
  urgency: 'watch', state: 'Collection gap'}, fine('services', 'Services'), fine('jobs', 'Jobs'), fine('backups', 'Backups')]};

describe('System Health tells one story', () => {
  it('a Collection gap in Trading readiness makes the Ready tile "Ready, with care", naming it', () => {
    expect(tradingCautions(SUMMARY)).toEqual([{name: 'Market data', state: 'Collection gap'}]);
    const ready = healthKpis(SUMMARY, true, STAGES).find((k) => k.id === 'ready');
    expect(ready.value).toBe('Ready, with care');
    expect(ready.change).toBe('Market data');
    expect(ready.state).toBe('act');
    expect(ready.help).toContain('Collection gap');
    expect(ready.asOf).toBe(STAGES.body.as_of);
  });
  it('the Session stages card shows the same verdict as the tile', () => {
    const tile = healthKpis(SUMMARY, true, STAGES).find((k) => k.id === 'ready');
    expect(stagesCard(STAGES, SUMMARY).verdict.value).toBe(tile.value);
  });
  it('with every Trading readiness item fine it stays "Ready"', () => {
    const calm = {...SUMMARY, items: SUMMARY.items.map((x) => (x.id === 'market' ? fine('market', 'Market data') : x))};
    expect(healthKpis(calm, true, STAGES).find((k) => k.id === 'ready').value).toBe('Ready');
  });
  it('a service answering with a warning is up but "to check", never "all up"', () => {
    const cards = ['ideas', 'broker', 'trades', 'market-data', 'collector', 'web'].map((id) => ({id, health: 'OK'}));
    expect(servicesFigure({cards: [...cards, {id: 'jobs', health: 'WARN'}]})).toEqual({value: '7 of 7', change: '1 to check'});
    expect(servicesFigure({cards: [...cards, {id: 'jobs', health: 'OK'}]}).change).toBe('all up');
  });
});
