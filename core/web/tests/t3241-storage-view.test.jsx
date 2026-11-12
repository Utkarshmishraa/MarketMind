// T-3241: System › Storage draws urgency-ranked cards: "Act now" first, then one card per kind of store (the one that
// needs action first); every store of the survey is still on the page, once. The storage survey arrives as the Storage
// tab's prepared read; a survey that could not be read says so with its reason.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {viewOf} from './support/system-view';

const F = vi.hoisted(() => ({}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = [], kpis = []}) => <div>{kpis.map(k => <i key={k.id} data-kpi={k.id}>{k.reason || ''}</i>)}
    {cards.map(c => <section key={c.id} data-card={c.id} data-urgency={c.urgency} data-w={c.w || 1}>
    <h3>{c.title}</h3>{c.body}</section>)}</div>}));
vi.mock('@/hooks/useSystemView', async (orig) => ({...(await orig()), useSystemView: () => F.view}));

import STORAGE from './fixtures/t1516-storage-view.json';

describe('T-3241 Storage view', () => {
  it('ranks the cards act now first and keeps every store on the page', async () => {
    F.view = viewOf({storage: STORAGE});
    const V = (await import('../components/system/StorageView.jsx')).default;
    const html = renderToStaticMarkup(<V />);
    const cards = [...html.matchAll(/data-card="([^"]+)" data-urgency="([^"]+)" data-w="(\d)"/g)].map(m => [m[1], m[2], m[3]]);
    expect(cards).toEqual([['act', 'act', '1'], ['stores-copies', 'act', '1'], ['stores-market', 'watch', '1'],
      ['stores-news', 'watch', '1'], ['stores-decisions', 'info', '1']]);
    for (const s of STORAGE.stores) expect(html.match(new RegExp(`data-store-row="${s.id}"`, 'g'))).toHaveLength(1);
    const act = html.slice(html.indexOf('data-card="act"'), html.indexOf('data-card="stores-copies"'));
    expect([...act.matchAll(/data-act-item="([^"]+)"/g)].map(m => m[1])).toEqual(['backup:nightly', 'backup:external', 'diskfile:compact', 'store:news', 'store:spool']);
  });

  it('a survey that could not be read says so with the reason, never an empty page that looks fine', async () => {
    F.view = viewOf({storage: {failed: 'RuntimeError: HTTP 503'}});
    const V = (await import('../components/system/StorageView.jsx')).default;
    const html = renderToStaticMarkup(<V />);
    expect(html).toContain('The storage survey could not be read: RuntimeError: HTTP 503');
    expect(html).toMatch(/data-kpi="backups">the storage view did not answer/);
  });
});
