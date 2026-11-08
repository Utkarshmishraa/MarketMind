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
  it('Today: Open, Closed today and Alerts on your trades say what is missing, why and (off-market) that the market is closed', async () => {
    const {PersonalTradesView} = await import('../components/personal/PersonalTrades.jsx');
    const html = inSession(<PersonalTradesView tab="today" loading={false} lanes={EMPTY_LANES} range={{from: '2026-10-31', to: '2026-10-31'}}
      selectedId={null} viewed={new Set()} errors={{}} strip={{lastSync: NOW}} ctx={{now: NOW, config: {}}} />);
    const e = empties(html);
    expect(e.find(t => t.startsWith('No open positions'))).toMatch(/Kite reports nothing open right now\. Market closed/);
    expect(e.find(t => t.startsWith('No trades closed today'))).toMatch(/once Kite reports its exit fill\. Market closed/);
    expect(html).toMatch(/data-testid="pt-alerts-empty"><div[^>]*data-testid="empty-state"/);
    expect(e.find(t => t.startsWith('No alert on your trades today'))).toMatch(/nears its stop or target.*Market closed/);
  });

  it('History: an empty Closed today and an empty range both use the shared empty state', async () => {
    const {PersonalTradesView} = await import('../components/personal/PersonalTrades.jsx');
    const html = inSession(<PersonalTradesView tab="history" view="trade" loading={false} lanes={EMPTY_LANES} range={{from: '2026-10-26', to: '2026-10-31'}}
      selectedId={null} viewed={new Set()} errors={{}} strip={{}} ctx={{now: NOW, config: {}}} />);
    const e = empties(html);
    expect(e.some(t => t.startsWith('No trades closed today'))).toBe(true);
    expect(e.find(t => t.startsWith('No earlier trades in this range'))).toMatch(/Widen the range/);
  });

  it('Performance: What to fix, the equity days, results by idea type, losing types and gave back say when they fill', async () => {
    const {FixList} = await import('../components/personal/Performance.jsx');
    expect(empties(inSession(<FixList fixes={[]} findings={[]} />))[0]).toMatch(/^Nothing to fix yet .*minimum number of trades/);
    const {default: IdeaTypeResults} = await import('../components/personal/IdeaTypeResults.jsx');
    expect(empties(inSession(<IdeaTypeResults byIdeaType={{rows: [], trades: 0, not_checked: 0}} />))[0]).toMatch(/^No closed trades in this period .*Pick a longer period/);
    const {default: LosingTypes} = await import('../components/personal/LosingTypes.jsx');
    expect(empties(inSession(<LosingTypes losingTypes={{state: 'OK', lookback_days: 30, rows: []}} />))[0]).toMatch(/^No losing trade type .*lost money over the lookback/);
    const {default: GaveBackRecord} = await import('../components/personal/GaveBackRecord.jsx');
    expect(empties(inSession(<GaveBackRecord record={{rows: []}} />))[0]).toMatch(/after the close/);
  });

  it('the evening notes list says it is empty and how it fills', async () => {
    const {EveningNotesView} = await import('../components/personal/EveningNotes.jsx');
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
