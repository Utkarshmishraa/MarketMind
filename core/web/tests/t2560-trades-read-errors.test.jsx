// @vitest-environment node
// T-2560 (owner 31 Oct): when a Trades card's read fails it says what could not be read in plain words, the time of the
// last good data (IST) when there is one, and a Retry that re-runs THAT read only (the card's own refetch, never a page
// reload); the raw error (HTTP code, exception, JSON) is only under Details. Fails on the old code: the cards printed the
// raw error on their face ("Closed trades: unavailable (HTTP 503 ...)") and most had no Retry at all.
// Failed-read fixtures, mocked refetches, fixed clock. The shared ErrorState is wrapped to record what each card passed.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {installMiniDom} from './support/mini-dom.js';

const shown = vi.hoisted(() => []);
vi.mock('next/navigation', () => ({useSearchParams: () => new URLSearchParams(''), useRouter: () => ({push() {}, replace() {}}), usePathname: () => '/'}));
vi.mock('../components/alerts-global/monitor-feed', async (orig) => ({...(await orig()), useMonitorFeed: () => ({data: {alerts: []}, error: ''})}));
vi.mock('../components/ui/ErrorState', async (orig) => {
  const real = await orig();
  const Recorded = (props) => { shown.push(props); return real.default(props); };
  return {...real, default: Recorded};
});

const NOW = Date.parse('2026-10-30T11:00:00+05:30');
const AT = Date.parse('2026-10-30T10:58:00+05:30');
const RAW = 'HTTP 503 {"detail":"TimeoutError: tracker"}';
const EMPTY_LANES = {open: [], carried: [], closedToday: [], earlier: []};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');
/** the card faces: the markup without the folded Details */
const face = html => text(html.replace(/<details[^>]*data-part="detail"[\s\S]*?<\/details>/g, ''));
const take = () => shown.splice(0, shown.length);

describe('T-2560 Trades: a failed read is a plain error with a scoped Retry', () => {


  it('the evening notes and the holdings news each retry their own read', async () => {
    const {EveningNotesView} = await import('../components/trades/EveningNotes.jsx');
    const {holdingsViewCards} = await import('../components/portfolio/holdings-cards.jsx');
    const notes = vi.fn(), news = vi.fn();
    take();
    const n = renderToStaticMarkup(<EveningNotesView notes={[]} notesError={RAW} notesAt={null} onRetryNotes={notes} screenshots={0} />);
    const view = {holdings: [{symbol: 'INFY'}], actNow: [], watch: [], withNews: [], concentration: {largest: null, topThreePct: null, perStock: []}, sectors: [], excluded: 0};
    const card = holdingsViewCards(view, {showRupees: false, kiteAt: null, news: {error: RAW, at: AT, retry: news}}).find(c => c.id === 'hold-news');
    const h = renderToStaticMarkup(<>{card.body}</>);
    expect(face(n)).toContain("Could not read today's notes");
    expect(face(h)).toContain('Could not read the news on what you hold');
    expect(face(h)).toContain('Last good data: 10:58 IST');
    for (const html of [n, h]) expect(face(html)).not.toMatch(/HTTP|503|TimeoutError/);
    expect(face(h)).not.toContain('No recent news');   // a failed read is never "nothing"
    const calls = take();
    calls.find(c => c.what === "today's notes").onRetry();
    calls.find(c => c.what === 'the news on what you hold').onRetry();
    expect([notes, news].map(fn => fn.mock.calls.length)).toEqual([1, 1]);
  });

  it('the shared ErrorState Retry button calls the read it was given, once per press', async () => {
    installMiniDom();
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    const {act} = await import('react');
    const {createRoot} = await import('react-dom/client');
    const {default: ErrorState} = await import('../components/ui/ErrorState');
    const retry = vi.fn();
    const host = document.createElement('div');
    const root = createRoot(host);
    await act(async () => { root.render(<ErrorState what="your positions" lastGood={AT} onRetry={retry} detail={RAW} />); });
    const find = (n) => (n.attributes?.['data-testid'] === 'error-retry' ? n : n.childNodes?.map(find).find(Boolean));
    const button = find(host);
    const props = button[Object.keys(button).find(k => k.startsWith('__reactProps$'))];
    await act(async () => { props.onClick({}); });
    expect(retry).toHaveBeenCalledTimes(1);
    await act(async () => { root.unmount(); });
    delete globalThis.IS_REACT_ACT_ENVIRONMENT;
  });
});
