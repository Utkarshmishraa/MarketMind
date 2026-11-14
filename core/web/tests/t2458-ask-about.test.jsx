// @vitest-environment node
// T-2458 Ask MarketMind v2: "Ask about <symbol>" on the pages where a subject is in view (a News story, a holding, the
// contract quick view; Market insight had one already) opens the one Ask panel with that subject through the mm:ask
// event. Old code: only Market insight had the button (the event existed, no page sent it).
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

const sent = vi.hoisted(() => []);
vi.mock('@/lib/ask-open', async (orig) => ({...(await orig()), openAsk: (s) => sent.push(s)}));
vi.mock('../lib/get-json', () => ({getJson: () => new Promise(() => {})}));
vi.mock('../components/chart/quick-view-context', async (orig) => ({...(await orig()), useContractQuickView: () => ({open() {}, staleSeconds: 60, closed: true})}));

describe('T-2458 Ask about buttons', () => {
  it('names the subject, opens the panel with it, and draws nothing for a non-symbol', async () => {
    const {default: AskAbout, askSubject} = await import('../components/ask/AskAbout.jsx');
    const html = renderToStaticMarkup(<AskAbout symbol="infy" />);
    expect(html).toContain('data-testid="ask-about"');
    expect(html).toContain('Ask about INFY');
    expect(renderToStaticMarkup(<AskAbout symbol="not a symbol" />)).toBe('');
    expect(askSubject(' tcs ')).toBe('TCS');
    const el = AskAbout({symbol: 'TCS'});
    el.props.onClick();
    expect(sent).toEqual(['TCS']);
  });

  it('the News story, a holding line and the quick view carry the button', async () => {
    const {holdingsViewCards} = await import('../components/portfolio/holdings-cards.jsx');
    const view = {holdings: [{symbol: 'INFY'}], actNow: [{symbol: 'INFY', dayChangeText: '+1.0%', pnl: null, why: ''}],
      watch: [], withNews: [], concentration: {largest: null, topThreePct: null, perStock: []}, sectorsKnown: false,
      sectors: [], sectorNote: null, excluded: 0};
    const cards = holdingsViewCards(view, {showRupees: false, kiteAt: null});
    const html = renderToStaticMarkup(<>{cards.map((c) => <div key={c.id}>{c.body}</div>)}</>);
    expect(html).toContain('Ask about INFY');
    // T-3380: the News story and the quick view are rendered (they were regexes over their JSX)
    const {mapStory} = await import('../components/ai/news/model');
    const {StoryFull} = await import('../components/ai/news/NewsBoard');
    const {DrawerProvider} = await import('../components/ui/Drawer');
    const story = (tickers) => mapStory({id: 'a', title: 'Story a', url: 'https://x.test/a', publishedAt: '2026-11-06T08:00:00Z',
      ingestedAt: '2026-11-06T08:50:00Z', tickers, region: 'IN'}, Date.parse('2026-11-06T11:20:00Z'));
    expect(renderToStaticMarkup(<DrawerProvider><StoryFull story={story(['INFY', 'TCS'])} /></DrawerProvider>)).toContain('Ask about INFY');   // the first company
    expect(renderToStaticMarkup(<DrawerProvider><StoryFull story={story([])} /></DrawerProvider>)).not.toContain('data-testid="ask-about"');
    const {ContractQuickView} = await import('../components/chart/ContractQuickView.jsx');
    const quick = (contract) => {
      const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
      return renderToStaticMarkup(<QueryClientProvider client={client}><ContractQuickView contract={contract} /></QueryClientProvider>);
    };
    // an option asks about its underlying; a stock about itself
    expect(quick({key: 'o', symbol: 'NIFTY26N1025200CE', exchange: 'NFO', kind: 'OPTION', underlying: 'NIFTY'})).toContain('Ask about NIFTY<');
    expect(quick({key: 's', symbol: 'RELIANCE', exchange: 'NSE', kind: 'EQUITY'})).toContain('Ask about RELIANCE<');
  });
});
