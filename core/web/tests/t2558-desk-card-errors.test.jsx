// @vitest-environment node
// T-2558 (owner 31 Oct): when a Desk case card's own read fails it says what could not be read in plain words, the time
// of the last good data (IST) when there is one, and a Retry that re-runs THAT read only (never a page reload); the raw
// error (HTTP code, exception, JSON) is only under Details. Fails on the old code: the Decision card's evidence failure
// was a page note whose hover text was the request path ("GET /inbox/...: HTTP 503"), the plan, budget and alert history
// failures left their cards silently empty or stale, the strike line printed "(HTTP 503 ...)" on its face, and the notes
// card "Your notes could not be read: ..." had no Retry.
// Failed-read fixtures, mocked refetches, fixed times. The shared ErrorState is wrapped to record what each card passed.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const shown = vi.hoisted(() => []);
vi.mock('../components/ui/ErrorState', async (orig) => {
  const real = await orig();
  const Recorded = (props) => { shown.push(props); return real.default(props); };
  return {...real, default: Recorded};
});

const AT = Date.parse('2026-11-02T10:58:00+05:30');
const RAW = 'HTTP 503 {"detail":"TimeoutError: ideas"}';
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');
const face = html => text(html.replace(/<details[^>]*data-part="detail"[\s\S]*?<\/details>/g, ''));
const take = () => shown.splice(0, shown.length);

describe('T-2558 Desk: a card whose read failed shows a plain error with a Retry of that read only', () => {
  it('readFailure names the read, its last good time and retries only that source', async () => {
    const {readFailure} = await import('../components/desk/useDeskReads.js');
    const refresh = vi.fn();
    const reads = {err: {plan: RAW}, at: {plan: AT, budget: AT}};
    const f = readFailure(reads, refresh, 'plan', 'today’s NIFTY plan');
    expect(f).toMatchObject({what: 'today’s NIFTY plan', lastGood: AT, detail: RAW});
    f.onRetry();
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(refresh).toHaveBeenCalledWith('plan');
    expect(readFailure(reads, refresh, 'budget', 'x')).toBeNull();   // a read that answered is never an error
  });

  it('the plan, size, alert-history and decision cards each show their own failure (old code: none did)', async () => {
    const {caseCards} = await import('../components/desk/deskCards.jsx');
    const {readFailure} = await import('../components/desk/useDeskReads.js');
    const refresh = vi.fn(), detailRetry = vi.fn();
    const reads = {err: {plan: RAW, budget: RAW, alertHistory: RAW}, at: {plan: AT}};
    const ctx = {T: null, steps: [], test: true, isAcked: () => false, actions: {}, glossary: {},
      failed: (name, what) => readFailure(reads, refresh, name, what),
      detailFailure: {what: 'this idea’s evidence', lastGood: null, detail: RAW, onRetry: detailRetry}};
    take();
    const cards = caseCards({key: 'k', kind: 'idea', src: {event_id: 'e1'}, idea: {}, test: true}, ctx);
    const shownCards = cards.filter(c => ['decision', 'size', 'plan', 'events'].includes(c.id));
    expect(shownCards.map(c => c.id).sort()).toEqual(['decision', 'events', 'plan', 'size']);
    const html = renderToStaticMarkup(<>{shownCards.map(c => <section key={c.id}>{c.body}</section>)}</>);
    const f = face(html);
    for (const what of ['today’s NIFTY plan', 'your Kite cash and risk budget', 'today’s alert history', 'this idea’s evidence']) {
      expect(f).toContain(`Could not read ${what}`);
    }
    expect(f).toContain('Last good data: 10:58 IST');
    expect(f).not.toMatch(/HTTP|503|TimeoutError|GET \//);
    const calls = take();
    calls.find(p => p.what === 'today’s NIFTY plan').onRetry();
    expect(refresh.mock.calls).toEqual([['plan']]);
    calls.find(p => p.what === 'today’s alert history').onRetry();
    expect(refresh.mock.calls).toEqual([['plan'], ['alertHistory']]);
    calls.find(p => p.what === 'this idea’s evidence').onRetry();
    expect(detailRetry).toHaveBeenCalledTimes(1);
  });

  it('the strike line: a failed option chain read is the plain error with a Retry of that read (old code: "(HTTP 503 ...)")', async () => {
    const {QueryClient, QueryClientProvider} = await import('@tanstack/react-query');
    const {INSIGHT_QUERIES} = await import('../hooks/useMarketInsight');
    const {default: OptionWallsLine} = await import('../components/desk/OptionWallsLine.jsx');
    const client = new QueryClient({defaultOptions: {queries: {retry: false, retryOnMount: false, gcTime: Infinity, staleTime: Infinity}}});
    const key = INSIGHT_QUERIES.oi('NIFTY').queryKey;
    client.getQueryCache().build(client, {queryKey: key}).setState({status: 'error', error: new Error(RAW), fetchStatus: 'idle'});
    const refetch = vi.spyOn(client.getQueryCache().find({queryKey: key}), 'fetch').mockResolvedValue(undefined);
    const watch = {kind: 'watch', src: {payload: {contract: {underlying: 'NIFTY', strike: 22900, option_type: 'CE'}}}, waitFacts: {voidAt: 22880}};
    take();
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><OptionWallsLine row={watch} now={AT} staleAfterS={120} /></QueryClientProvider>);
    expect(face(html)).toContain('Could not read the NIFTY option chain');
    expect(face(html)).not.toMatch(/HTTP|503|TimeoutError/);
    const [chain] = take();
    await chain.onRetry();
    expect(refetch).toHaveBeenCalledTimes(1);
    client.clear();
  });

  it('the Desk page no longer prints the evidence request path on a failure', async () => {
    const {readFileSync} = await import('node:fs');
    const app = readFileSync(new URL('../components/desk/DeskApp.jsx', import.meta.url), 'utf8');
    expect(app).not.toContain('GET /inbox/');
    expect(app).not.toContain('Evidence read failed');
  });
});
