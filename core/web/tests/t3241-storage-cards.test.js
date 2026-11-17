// T-3241 (owner 8 Nov 2026: System › Storage was one long narrow list beside a small settings box, half the page empty):
// the Storage view as urgency-ranked cards. The model sorts the survey's stores into a few kinds (one card each), puts the
// cards that need action first, and lists every copy, disk and store that is not OK in one "Act now" list (act now
// before check). Fails on the old code: storage-model had no storeGroups / actNowItems / storeFacts.
import {describe, expect, it} from 'vitest';
import {actNowItems, storeFacts, storeGroups, storeKind, storeRows, STORE_KINDS} from '../components/system/storage-model';
import {LAYOUT} from '../lib/ui-layout.js';
import STORAGE from './fixtures/t1516-storage-view.json';

const NOW = Date.parse('2026-11-08T10:00:00+05:30');

describe('T-3241 storage cards', () => {
  it('lists every copy, disk and store that is not OK, act now first, copies before stores', () => {
    const items = actNowItems(STORAGE, NOW);
    expect(items.map(i => `${i.kind}:${i.id}:${i.level}`)).toEqual([
      'backup:nightly:act', 'backup:external:check', 'diskfile:compact:check', 'store:news:check', 'store:spool:check']);
    expect(items[0]).toMatchObject({name: 'Nightly snapshot', tone: 'crit'});
    expect(items.every(i => typeof i.why === 'string')).toBe(true);
    expect(actNowItems(null)).toEqual([]);
  });

  it('an act-now store ranks above a check copy', () => {
    const view = {...STORAGE, backups: STORAGE.backups.map(b => ({...b, level: b.id === 'external' ? 'check' : 'ok'})),
      stores: STORAGE.stores.map(s => (s.id === 'tapes' ? {...s, level: 'act'} : s))};
    expect(actNowItems(view, NOW).map(i => i.id)).toEqual(['tapes', 'external', 'compact', 'news', 'spool']);
  });

  it('groups the stores by kind, keeps the service order inside a card and every store once', () => {
    const groups = storeGroups(STORAGE, NOW);
    const ids = groups.flatMap(g => g.rows.map(r => r.id));
    expect(ids.sort()).toEqual(storeRows(STORAGE, NOW).map(r => r.id).sort());
    const market = groups.find(g => g.id === 'market');
    expect(market.rows.map(r => r.id)).toEqual(['spool', 'tapes', 'backtest', 'history-days-cache']);
    expect(groups.find(g => g.id === 'news').rows.map(r => r.id)).toEqual(['news']);
    expect(groups.find(g => g.id === 'decisions').rows.map(r => r.id)).toEqual(['decisions']);
  });

  it('puts the cards that need action first: the failed snapshot makes Backups and disks act now', () => {
    const groups = storeGroups(STORAGE, NOW);
    expect(groups.map(g => [g.id, g.urgency])).toEqual([
      ['copies', 'act'], ['market', 'watch'], ['news', 'watch'], ['decisions', 'info']]);
    const copies = groups[0];
    expect(copies.backups.map(b => b.id)).toEqual(['nightly', 'external', 'after_close', 'safety']);
    expect(copies.disks.map(d => d.id)).toEqual(['docker', 'backup']);
    expect(copies.rows).toEqual([]);
  });

  it('with everything OK the kinds keep the page order', () => {
    const ok = {...STORAGE, backups: STORAGE.backups.map(b => ({...b, level: 'ok'})), stores: STORAGE.stores.map(s => ({...s, level: 'ok'})),
      disk_files: STORAGE.disk_files.map(f => ({...f, level: 'ok'}))};
    const order = STORE_KINDS.map(k => k.id);
    const got = storeGroups(ok, NOW).map(g => g.id);
    expect(got).toEqual(order.filter(id => got.includes(id)));
    expect(actNowItems(ok, NOW)).toEqual([]);
  });

  it('knows a store by its id, else by its data volume', () => {
    expect(storeKind({id: 'trades', where: ['tracker-state']})).toBe('decisions');
    expect(storeKind({id: 'operations-log', where: ['orchestrator-state']})).toBe('ops');
    expect(storeKind({id: 'upgrade-copies', where: ['orchestrator-state', 'replay-data']})).toBe('copies');
    expect(storeKind({id: 'something-new', where: ['replay-data']})).toBe('market');
    expect(storeKind({id: 'unknown'})).toBe('ops');
  });

  it('says a row in a few plain words: held, kept, growth', () => {
    const rows = Object.fromEntries(storeRows(STORAGE, NOW).map(r => [r.id, storeFacts(r).map(f => f.text)]));
    expect(rows.spool).toEqual([expect.stringMatching(/held$/), 'kept 3 days + today', expect.stringMatching(/^\+.+ a day$/)]);
    expect(rows.decisions[1]).toBe('kept forever');
    expect(rows['history-days-cache'][1]).toBe('kept up to 256 MB');
    expect(rows.news).toEqual(['days unknown', 'kept 30 days', 'growth unknown']);
    for (const facts of Object.values(rows)) for (const f of facts) expect(f.split(/\s+/).length).toBeLessThanOrEqual(LAYOUT.glanceWords);
  });
});
