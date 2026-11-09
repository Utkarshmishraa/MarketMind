// @vitest-environment node
// T-2543 (owner 31 Oct): every Trades card that can be empty draws the shared EmptyState (components/ui) with what is
// missing, why, and when it fills; off-market the session words come from the shell's session answer, never a clock of
// its own. Fails on the old code: these cards drew a bare grey line (or nothing: History's Closed today, the evening
// notes list) without the shared empty state. Empty fixtures, fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {EmptySessionContext} from '../components/ui/EmptyState';

vi.mock('next/navigation', () => ({useSearchParams: () => new URLSearchParams(''), useRouter: () => ({push() {}, replace() {}}), usePathname: () => '/'}));
vi.mock('../components/alerts-global/monitor-feed', async (orig) => ({...(await orig()), useMonitorFeed: () => ({data: {alerts: []}, error: ''})}));

const NOW = Date.parse('2026-10-31T11:00:00+05:30');   // a Saturday: the shell's answer says CLOSED
const CLOSED = {mode: 'CLOSED', as_of: '2026-10-31T11:00:00+05:30', trading_day: false};
const EMPTY_LANES = {open: [], carried: [], closedToday: [], earlier: []};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const inSession = (node, session = CLOSED) => renderToStaticMarkup(<EmptySessionContext.Provider value={session}>{node}</EmptySessionContext.Provider>);
/** each shared empty state in the markup: its words */
const empties = html => [...html.matchAll(/data-testid="empty-state"[^>]*>([\s\S]*?)<\/div><\/div>/g)].map(m => text(m[1]).trim());

describe('T-2543 Trades: honest empty states on every card', () => {



  it('the evening notes list says it is empty and how it fills', async () => {
    const {EveningNotesView} = await import('../components/trades/EveningNotes.jsx');
    const html = inSession(<EveningNotesView notes={[]} notesError="" screenshots={0} onSaveNote={() => {}} onSaveShot={() => {}} />);
    expect(empties(html)[0]).toMatch(/^No evening notes today .*each saved note shows here/);
  });

  it('Holdings: news on what you hold, concentration without prices, and an empty Kite account', async () => {
    const {holdingsViewCards} = await import('../components/portfolio/holdings-cards.jsx');
    const view = {holdings: [{symbol: 'INFY'}], actNow: [], watch: [], withNews: [],
      concentration: {largest: null, topThreePct: null, perStock: []}, sectorsKnown: false, sectors: [], excluded: 0};
    const cards = holdingsViewCards(view, {showRupees: false, kiteAt: null});
    const news = inSession(cards.find(c => c.id === 'hold-news').body);
    expect(empties(news)[0]).toMatch(/^No recent news on what you hold .*No story in 3 days names a stock you hold/);
    const conc = inSession(cards.find(c => c.id === 'concentration').body);
    expect(empties(conc)[0]).toMatch(/^Waiting for Kite last prices .*needs its last price from Kite/);
    const {KiteHoldingsBody} = await import('../components/portfolio/PortfolioPage.jsx');
    expect(empties(inSession(<KiteHoldingsBody rows={[]} />))[0]).toMatch(/^No holdings in Kite /);
  });
});
