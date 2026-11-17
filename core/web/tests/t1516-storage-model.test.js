import {describe, expect, it} from 'vitest';
import {backupRows, dayText, diskRows, headline, spanText, storageKpis, storeFacts, storeRows} from '../components/system/storage-model';
import {sizeText} from '../lib/ui-core/size.js';
import {internalTokens} from '../lib/ui-core/plain-words.js';
import STORAGE from './fixtures/t1516-storage-view.json';

// T-1516 System › Storage view model on the decisions service's own answer (tests/fixtures/t1516-storage-view.json,
// kept equal to core/orchestrator/storage_view.py by its pytest). The service decides levels and order; this only words them.
const NOW = Date.parse('2026-10-23T22:30:00+05:30');
const byId = list => Object.fromEntries(list.map(k => [k.id, k]));

describe('T-1516 storage model', () => {
  it('formats sizes, days and spans', () => {
    expect([sizeText(1300 * 2 ** 20), sizeText(90 * 2 ** 20), sizeText(2048), sizeText(12), sizeText(null)]).toEqual(['1.3 GB', '90 MB', '2 KB', '12 B', '—']);
    expect([dayText('2026-10-15', 2026), dayText('2016-10-21', 2026), dayText('bad', 2026)]).toEqual(['15 Oct', '21 Oct 2016', '']);
    expect([spanText(1), spanText(9), spanText(3654), spanText(null)]).toEqual(['1 day', '9 days', '10.0 years', '']);
  });

  it('keeps the service order (act / check first) and says each row in words', () => {
    const rows = storeRows(STORAGE, NOW);
    expect(rows.map(r => [r.id, r.word])).toEqual([['news', 'Check'], ['spool', 'Check'], ['decisions', 'OK'], ['tapes', 'OK'], ['backtest', 'OK'], ['history-days-cache', 'OK']]);
    const spool = byId(rows).spool;
    // T-3809: a rule of N days keeps N days plus today, and the card says so (old: "3 days" beside "7 days held")
    expect([spool.held, spool.range, spool.size, spool.growth, spool.kept]).toEqual(['7 days', '17 Oct – 23 Oct', '1.3 GB', '+41.4 MB', '3 days + today']);
    const news = byId(rows).news;
    expect([news.held, news.size, news.growth, news.kept]).toEqual(['—', '10 MB', '—', '30 days']);
    expect(byId(rows).backtest.kept).toBe('Forever');
    const detail = Object.fromEntries(spool.detail);
    expect(detail['Set by']).toBe('live signal recorder settings: spool keep days');
    expect(spool.settingTitle).toBeUndefined();   // the raw setting name is not on screen (its words are 'Set by')
    // T-1551: the last clean-up time of a store whose owner records it; none for a store without a record
    expect(detail['Last clean-up']).toBe('16 Oct 16:00: 1 day removed');
    expect(Object.fromEntries(byId(rows).decisions.detail)['Last clean-up']).toBeUndefined();
    for (const r of rows) expect(internalTokens(r.detail.map(([k, v]) => `${k} ${v}`).join(' ')), r.id).toEqual([]);
  });

  it('T-3809: says sessions held and an empty-by-design store in the service words, never a calendar span', () => {
    // System page 17 Nov 2026: "Option chain snapshots 9 days held, kept 5" for exactly its 5 sessions plus today
    const view = {stores: [
      {id: 'option-chain', name: 'Option chain snapshots', state: 'ok', level: 'ok', first_day: '2026-11-08', last_day: '2026-11-16',
       span_days: 9, held_text: '6 sessions', kept_text: '5 sessions + today'},
      {id: 'raw-spool', name: 'Raw capture spool', state: 'ok', level: 'ok', bytes: 0, files: 0, held_text: 'empty', why: 'empty between sessions'},
    ]};
    const [chain, spool] = storeRows(view, NOW);
    expect([chain.held, chain.kept]).toEqual(['6 sessions', '5 sessions + today']);
    expect(storeFacts(chain).map(f => f.text).slice(0, 2)).toEqual(['6 sessions held', 'kept 5 sessions + today']);
    expect(storeFacts(spool)[0].text).toBe('empty now');
  });

  it('puts the failed copy first in the KPIs and the line; disks with days left', () => {
    const k = byId(storageKpis(STORAGE, {now: NOW}));
    expect(storageKpis(STORAGE, {now: NOW}).map(x => x.id)).toEqual(['backups', 'docker', 'backupdrive', 'stored']);
    expect(k.backups).toMatchObject({value: 'Failed', change: 'Nightly snapshot', state: 'crit'});
    expect(k.docker).toMatchObject({value: '200 GB', state: 'ok', change: 'over a year left'});
    expect(k.stored).toMatchObject({value: sizeText(STORAGE.total_bytes), change: '6 stores', state: 'act', asOf: STORAGE.measured_at});
    expect(headline(STORAGE)).toMatchObject({tone: 'crit', word: 'Act now'});
    expect(backupRows(STORAGE, NOW)[0]).toMatchObject({id: 'nightly', word: 'Failed', tone: 'crit', when: 'last good 22 Oct 04:30'});
    expect(diskRows(STORAGE).map(d => d.id)).toEqual(['docker', 'backup']);
  });

  it('unknown stays unknown: loading, failed read, no survey', () => {
    expect(storageKpis(null, {loading: true}).every(k => k.loading && k.value === null)).toBe(true);
    expect(storageKpis(null, {failed: true}).every(k => k.reason === 'the storage view did not answer')).toBe(true);
    const empty = {...STORAGE, stores: [], total_bytes: null};
    expect(byId(storageKpis(empty, {now: NOW})).stored).toMatchObject({value: null, reason: 'no storage survey yet'});
    expect(storeRows(empty)).toEqual([]);
  });

  // T-1558 (live check 1 Nov 2026): the history cache is left out of the nightly snapshot, but its row said nothing
  it('a store left out of the nightly backup says so in plain words; a backed-up or unsaid one does not', () => {
    const rows = byId(storeRows(STORAGE, NOW));
    const cache = rows['history-days-cache'];
    expect(cache.backupNote).toBe('Not in nightly backup');   // the face (a glance, T-2532); the sentence is its tooltip
    expect(cache.backupWhy).toBe('Not in the nightly backup: it can be fetched again from Kite');
    expect(Object.fromEntries(cache.detail)['Nightly backup']).toBe('Not in the nightly backup: it can be fetched again from Kite');
    expect(rows.backtest.backupNote).toBe('');
    expect(Object.fromEntries(rows.backtest.detail)['Nightly backup']).toBe('Included');
    expect(rows.tapes.backupNote).toBe('');
    expect(Object.fromEntries(rows.tapes.detail)['Nightly backup']).toBeUndefined();   // an older survey: not said
  });

  // T-2627 (1 Nov 2026): the history cache's 256 is a size cap in MB; the row said 'Kept 256 days'
  it('a size cap reads as a size, never as days', () => {
    const rows = byId(storeRows(STORAGE, NOW));
    expect(rows['history-days-cache'].kept).toBe('Up to 256 MB');
    expect(rows.decisions.kept).toMatch(/^\d+ days$|^Forever$/);
  });
});
