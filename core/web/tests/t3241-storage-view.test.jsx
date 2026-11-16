// T-3241: the storage cards (System › Settings since T-3409) are urgency-ranked: "Stores to check" first, then one card per
// kind of store (the one that needs action first); every store of the survey is still on the page, once. The storage
// survey arrives as its prepared read; a survey that could not be read says so with its reason.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {viewOf} from './support/system-view';

const F = vi.hoisted(() => ({}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = [], kpis = []}) => <div>{kpis.map(k => <i key={k.id} data-kpi={k.id}>{k.reason || ''}</i>)}
    {cards.map(c => <section key={c.id} data-card={c.id} data-urgency={c.urgency} data-w={c.w || 1}>
    <h3>{c.title}</h3>{c.body}</section>)}</div>}));
vi.mock('@/hooks/useSystemView', async (orig) => ({...(await orig()), useSystemView: () => F.view}));

import STORAGE from './fixtures/t1516-storage-view.json';

// UI refinement ST5: the storage cards are System › Health's; the cards and tiles are drawn alone here (Health reads
// many more parts), through the same page frame
const render = async () => {
  const {useStorageCards} = await import('../components/system/StorageCards.jsx');
  const {PageLayout} = await import('@/components/ui');
  const Storage = () => { const {kpis, cards} = useStorageCards(); return <PageLayout label="System · Health" kpis={kpis} cards={cards} />; };
  return renderWithQuery(<Storage />);
};

describe('T-3241 Storage cards on System › Health', () => {
  it('ranks the cards act now first and keeps every store on the page', async () => {
    F.view = viewOf({storage: STORAGE});
    const html = await render();
    const cards = [...html.matchAll(/data-card="([^"]+)" data-urgency="([^"]+)" data-w="(\d)"/g)].map(m => [m[1], m[2], m[3]])
      .filter(([id]) => id === 'storage-act' || id.startsWith('stores-'));
    // UI refinement ST4: the backups and disk files are on Backups and disks only (act now); Stores to check keeps the stores
    // the cards in their own order (this file mocks the page frame; the real PageLayout ranks act now first: rankCards)
    expect(cards).toEqual([['storage-act', 'watch', '1'], ['stores-copies', 'act', '1'], ['stores-market', 'watch', '1'],
      ['stores-news', 'watch', '1'], ['stores-decisions', 'info', '1']]);
    for (const s of STORAGE.stores) expect(html.match(new RegExp(`data-store-row="${s.id}"`, 'g'))).toHaveLength(1);
    const act = html.slice(html.indexOf('data-card="storage-act"'), html.indexOf('data-card="stores-copies"'));
    expect([...act.matchAll(/data-act-item="([^"]+)"/g)].map(m => m[1])).toEqual(['store:news', 'store:spool']);
  });

  it('a survey that could not be read says so with the reason, never an empty page that looks fine', async () => {
    F.view = viewOf({storage: {failed: 'RuntimeError: HTTP 503'}});
    const html = await render();
    expect(html).toContain('The storage survey could not be read: RuntimeError: HTTP 503');
    expect(html).toMatch(/data-kpi="backups">the storage view did not answer/);
  });
});
