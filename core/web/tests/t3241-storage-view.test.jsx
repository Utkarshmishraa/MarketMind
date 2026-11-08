// T-3241: System › Storage draws urgency-ranked cards: "Act now" first, then one card per kind of store (the one that
// needs action first), then Every setting two columns wide; every store of the survey is still on the page, once.
// Fails on the old code: the page had two cards (one long "Data stores" table and "Every setting").
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const read = vi.hoisted(() => data => ({data, isError: false, isPending: false, isFetched: true, status: 'success', error: null,
  refetch: () => {}, reload: () => {}}));
const F = vi.hoisted(() => ({}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = []}) => <div>{cards.map(c => <section key={c.id} data-card={c.id} data-urgency={c.urgency} data-w={c.w || 1}>
    <h3>{c.title}</h3>{c.body}</section>)}</div>}));
vi.mock('@/hooks/useSystem', () => ({
  useStorage: () => read(F.storage), useSettingsOverview: () => read({settings: []}),
  useControlReads: () => ({today: read(null), batch: read(null), testMode: read(null), engine: read(null), cap: read(undefined),
    dayLoss: read(undefined), switches: read(null)}),
}));

import STORAGE from './fixtures/t1516-storage-view.json';

describe('T-3241 Storage view', () => {
  it('ranks the cards act now first and keeps every store on the page', async () => {
    F.storage = STORAGE;
    const V = (await import('../components/system/StorageView.jsx')).default;
    const html = renderToStaticMarkup(<V />);
    const cards = [...html.matchAll(/data-card="([^"]+)" data-urgency="([^"]+)" data-w="(\d)"/g)].map(m => [m[1], m[2], m[3]]);
    expect(cards).toEqual([['act', 'act', '1'], ['stores-copies', 'act', '1'], ['stores-market', 'watch', '1'],
      ['stores-news', 'watch', '1'], ['stores-decisions', 'info', '1'], ['settings', 'info', '2']]);
    for (const s of STORAGE.stores) expect(html.match(new RegExp(`data-store-row="${s.id}"`, 'g'))).toHaveLength(1);
    const act = html.slice(html.indexOf('data-card="act"'), html.indexOf('data-card="stores-copies"'));
    expect([...act.matchAll(/data-act-item="([^"]+)"/g)].map(m => m[1])).toEqual(['backup:nightly', 'backup:external', 'store:news', 'store:spool']);
  });
});
