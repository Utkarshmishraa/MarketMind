// @vitest-environment node
// T-2458 Ask MarketMind v2: "Ask about <symbol>" on the pages where a subject is in view (a News story, a holding, the
// contract quick view; Market insight had one already) opens the one Ask panel with that subject through the mm:ask
// event. Old code: only Market insight had the button (the event existed, no page sent it).
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {readFileSync} from 'node:fs';

const sent = vi.hoisted(() => []);
vi.mock('@/lib/ask-open', async (orig) => ({...(await orig()), openAsk: (s) => sent.push(s)}));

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
    const news = readFileSync(new URL('../components/ai/news/NewsBoard.tsx', import.meta.url), 'utf8');
    const quick = readFileSync(new URL('../components/chart/ContractQuickView.jsx', import.meta.url), 'utf8');
    expect(news).toContain('<AskAbout symbol={story.symbols[0]} />');
    expect(quick).toContain('<AskAbout symbol={contract.underlying || contract.symbol} />');
  });
});
