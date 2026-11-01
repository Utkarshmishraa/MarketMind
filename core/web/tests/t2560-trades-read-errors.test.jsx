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
  it('Today: positions and closed trades each say what failed, their last good time and retry only their own read', async () => {
    const {PersonalTradesView} = await import('../components/personal/PersonalTrades.jsx');
    const positions = {at: AT, reload: vi.fn()}, trades = {at: null, reload: vi.fn()};
    take();
    const html = renderToStaticMarkup(<PersonalTradesView tab="today" loading={false} lanes={EMPTY_LANES} range={{from: '2026-10-30', to: '2026-10-30'}}
      selectedId={null} viewed={new Set()} errors={{positions: RAW, trades: 'TypeError: Failed to fetch'}} reads={{positions, trades}}
      strip={{}} ctx={{now: NOW, config: {}}} />);
    const f = face(html);
    expect(f).toContain('Could not read your positions');
    expect(f).toContain('Last good data: 10:58 IST');
    expect(f).toContain('Could not read your closed trades');
    expect(f).toContain('No good data read yet.');
    expect(f).not.toMatch(/HTTP|503|TimeoutError|TypeError/);
    expect(html).toContain('Details');   // the raw text is kept, folded
    const calls = take();
    const pos = calls.find(p => p.what === 'your positions'), closed = calls.find(p => p.what === 'your closed trades');
    pos.onRetry();
    expect(positions.reload).toHaveBeenCalledTimes(1);
    expect(trades.reload).not.toHaveBeenCalled();
    closed.onRetry();
    expect(trades.reload).toHaveBeenCalledTimes(1);
    expect(positions.reload).toHaveBeenCalledTimes(1);
  });

  it('a closed trade whose file failed retries that file read only', async () => {
    const {tradeCards} = await import('../components/personal/TradeFile.jsx');
    const retry = vi.fn();
    take();
    const cards = tradeCards({id: 'P9', kind: 'closed', p: {id: 'P9', view: 'list', status: 'CLOSED'}}, {now: NOW, tradeFileError: RAW, tradeFileRetry: retry});
    const html = renderToStaticMarkup(<>{cards[0].body}</>);
    expect(face(html)).toContain("Could not read this trade's file");
    expect(face(html)).not.toMatch(/HTTP|503|TimeoutError/);
    take().find(p => p.what === "this trade's file").onRetry();
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it('Performance, the evening notes and the holdings news each retry their own read', async () => {
    const {default: Performance} = await import('../components/personal/Performance.jsx');
    const {EveningNotesView} = await import('../components/personal/EveningNotes.jsx');
    const {holdingsViewCards} = await import('../components/portfolio/holdings-cards.jsx');
    const perf = vi.fn(), notes = vi.fn(), news = vi.fn();
    take();
    const p = renderToStaticMarkup(<Performance data={null} error={RAW} at={null} onRetry={perf} period="month" noCharts />);
    const n = renderToStaticMarkup(<EveningNotesView notes={[]} notesError={RAW} notesAt={null} onRetryNotes={notes} screenshots={0} />);
    const view = {holdings: [{symbol: 'INFY'}], actNow: [], watch: [], withNews: [], concentration: {largest: null, topThreePct: null, perStock: []}, sectors: [], excluded: 0};
    const card = holdingsViewCards(view, {showRupees: false, kiteAt: null, news: {error: RAW, at: AT, retry: news}}).find(c => c.id === 'hold-news');
    const h = renderToStaticMarkup(<>{card.body}</>);
    expect(face(p)).toContain('Could not read your results for this period');
    expect(face(n)).toContain("Could not read today's notes");
    expect(face(h)).toContain('Could not read the news on what you hold');
    expect(face(h)).toContain('Last good data: 10:58 IST');
    for (const html of [p, n, h]) expect(face(html)).not.toMatch(/HTTP|503|TimeoutError/);
    expect(face(h)).not.toContain('No recent news');   // a failed read is never "nothing"
    const calls = take();
    calls.find(c => c.what === 'your results for this period').onRetry();
    calls.find(c => c.what === "today's notes").onRetry();
    calls.find(c => c.what === 'the news on what you hold').onRetry();
    expect([perf, notes, news].map(fn => fn.mock.calls.length)).toEqual([1, 1, 1]);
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
