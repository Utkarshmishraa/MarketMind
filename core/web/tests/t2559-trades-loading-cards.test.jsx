// @vitest-environment node
// T-2559 (owner 31 Oct): while Trades reads its data every card shows its title and the shared loading skeleton, never
// a blank box. Trades passed no card while the trades and positions were read (no trade to select). Fails on the old
// code: Trades draws no card. Pending query fixture, fixed clock, the first render. (Holdings keeps its one loading
// card until Kite and the imported list answer: its titled cards moved when they did, CLS 0.013 against 0.0001.)
import {describe, expect, it, vi} from 'vitest';
import {renderToString} from 'react-dom/server';
import {expectPendingCards} from './support/card-skeleton.js';

vi.mock('next/navigation', () => ({useSearchParams: () => new URLSearchParams(''), useRouter: () => ({push() {}, replace() {}}), usePathname: () => '/'}));

const EMPTY_LANES = {open: [], carried: [], closedToday: [], earlier: []};

describe('T-2559 Trades cards while its reads are pending', () => {
  it('Trades › Today: the trade\'s cards, each with its title and a skeleton, while trades and positions are read', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-10-23T06:33:00Z'));
    const {PersonalTradesView} = await import('../components/personal/PersonalTrades.jsx');
    const {PENDING_TRADE_CARDS} = await import('../components/personal/TradeFile.jsx');
    const html = renderToString(<PersonalTradesView loading lanes={EMPTY_LANES} range={{from: '2026-10-23', to: '2026-10-23'}} selectedId={null}
      viewed={new Set()} errors={{}} strip={{}} ctx={{now: Date.now(), config: {}}} />);
    const cards = expectPendingCards(html, PENDING_TRADE_CARDS.map(([id]) => id));
    expect(cards.map(c => c.title)).toEqual(PENDING_TRADE_CARDS.map(([, title]) => title));
  });

  it('Trades › Today: once read with no trade, no card is drawn (the list says why), so the skeleton is not a fake trade', async () => {
    const {PersonalTradesView} = await import('../components/personal/PersonalTrades.jsx');
    const html = renderToString(<PersonalTradesView loading={false} lanes={EMPTY_LANES} range={{from: '2026-10-23', to: '2026-10-23'}} selectedId={null}
      viewed={new Set()} errors={{}} strip={{}} ctx={{now: Date.now(), config: {}}} />);
    expect(html).not.toContain('<article');
  });

});
