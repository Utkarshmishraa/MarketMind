// T-3758: your watch list is kept on the server. The web reads it from the Tracker (lib/personal-watch), writes through the
// same-origin proxy, imports the old browser list ONCE (an empty list too) and deletes the old key only after the server
// answered. Old behaviour: the list lived only in this browser's localStorage. SIMULATED fetch; no browser, no network.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {addWatch, importWatch, removeWatch, watchItems} from '../lib/personal-watch';
import {importOldList} from '../components/chart/use-watch-list';
import {manualWatchKey} from '../components/chart/manual-watch';

const reply = (body, status = 200) => ({ok: status < 400, status, json: async () => body});
afterEach(() => vi.unstubAllGlobals());

describe('T-3758 the server watch list', () => {
  it('draws the served names newest first with their label and exchange, never the server-only fields', () => {
    const items = watchItems({items: [{kind: 'stock', symbol: 'INFY', label: 'Infosys', exchange: 'NSE', added_at: 'x', key: 'stock:NSE:INFY', note: 'results'},
      {kind: 'index', symbol: 'NIFTY', label: ''}]});
    expect(items).toEqual([{kind: 'stock', symbol: 'INFY', label: 'Infosys', exchange: 'NSE', note: 'results'}, {kind: 'index', symbol: 'NIFTY', label: 'NIFTY'}]);
    expect(manualWatchKey(items[0])).toBe('stock:NSE:INFY');   // the rail's key is the server's key
    expect(watchItems(null)).toEqual([]);
  });

  it('adds, imports and removes through the tracker routes; a refusal says its reason', async () => {
    const calls = [];
    vi.stubGlobal('fetch', async (url, init) => { calls.push([init.method, String(url), init.body ? JSON.parse(init.body) : null]); return reply({items: [], imported: true}); });
    await addWatch({kind: 'stock', symbol: 'INFY', label: 'Infosys', exchange: 'NSE'});
    await importWatch([{kind: 'index', symbol: 'NIFTY', label: 'NIFTY'}]);
    await removeWatch('stock:NSE:INFY');
    expect(calls.map(c => [c[0], c[1].replace(/^.*\/api\/trades/, '/api/trades')])).toEqual([
      ['POST', '/api/trades/personal/watch'], ['POST', '/api/trades/personal/watch'], ['DELETE', '/api/trades/personal/watch/stock%3ANSE%3AINFY']]);
    expect(calls[0][2]).toEqual({item: {kind: 'stock', symbol: 'INFY', label: 'Infosys', exchange: 'NSE'}});
    expect(calls[1][2]).toEqual({source: 'BROWSER_IMPORT', items: [{kind: 'index', symbol: 'NIFTY', label: 'NIFTY'}]});
    vi.stubGlobal('fetch', async () => reply({detail: 'send one name (item) or several (items)'}, 422));
    await expect(addWatch({kind: 'stock', symbol: 'X', label: 'X'})).rejects.toThrow('send one name (item) or several (items)');
    vi.stubGlobal('fetch', async () => { throw new Error('down'); });
    await expect(removeWatch('a:b:c')).rejects.toThrow('Your watch list could not be reached');
  });

  it('imports the old browser list once, empty or not, and deletes the old key only after the server answered', async () => {
    const store = new Map([['marketmind.chart.manual-watch.v1', JSON.stringify([{kind: 'stock', symbol: 'INFY', label: 'Infosys'}])]]);
    const storage = {getItem: k => store.get(k) ?? null, removeItem: k => store.delete(k)};
    const sent = [];
    const importer = async items => { sent.push(items); return {items, imported: true}; };
    expect(await importOldList({items: [], imported: true}, storage, importer)).toBeNull();   // already imported: nothing sent
    expect(store.size).toBe(1);
    const list = await importOldList({items: [], imported: false}, storage, importer);
    expect(sent).toEqual([[{kind: 'stock', symbol: 'INFY', label: 'Infosys'}]]);
    expect(list.imported).toBe(true);
    expect(store.size).toBe(0);   // old key deleted (retire = delete)
    await importOldList({items: [], imported: false}, storage, importer);
    expect(sent[1]).toEqual([]);   // an empty browser list is still sent, so the server marks the import done
    const failing = new Map([['marketmind.chart.manual-watch.v1', '[{"kind":"index","symbol":"NIFTY"}]']]);
    await expect(importOldList({imported: false}, {getItem: k => failing.get(k) ?? null, removeItem: k => failing.delete(k)},
      async () => { throw new Error('unreachable'); })).rejects.toThrow('unreachable');
    expect(failing.size).toBe(1);   // the key stays for the next read
  });
});
