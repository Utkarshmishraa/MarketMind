// T-3460 follow-up (13 Nov 2026: a RADICO 4650 CE idea, the owner bought the 4750 CE): a trade tied to an idea by a
// nearby strike says so in plain words on the Trades file and the Day review, distinct from a same-contract match.
// Fixed SIMULATED data; no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';
import {cardDetail} from '../components/backtesting/day-review';
import {ideaMatchLine, nearbyText} from '../lib/idea-match-words.js';

vi.mock('next/navigation', () => ({usePathname: () => '/personal-trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {ClosedFileView} = await import('../components/trades/TradeFile.jsx');

const LABEL = 'from the RADICO 4650 CE idea, other strike (4750)';
const NOW = Date.parse('2026-11-13T15:00:00+05:30');
const ROW = {id: 'c1', name: 'RADICO 4750 CE (simulated)', symbol: 'RADICO26NOV4750CE', underlying: 'RADICO', word: 'won'};
const ITEM = link => ({idea_link: link, review: {checks: []}, fills: [], events: []});
const CARD = own => ({idea_id: 'radico', state: 'TAKEN', levels: {entry: 120, stop: 108, targets: [140]}, outcome: {}, gates: [], own_trade: own});

describe('T-3460: nearby-strike trades are labelled', () => {
  it('the words: nearby is labelled and short, an exact match is not called nearby', () => {
    expect(nearbyText({nearby_label: LABEL})).toBe(`Nearby strike: ${LABEL}`);
    expect(nearbyText({nearby_label: 'x'.repeat(200)}).length).toBeLessThan(100);
    expect(ideaMatchLine({idea_id: 'radico', basis: 'NEARBY_STRIKE', nearby_label: LABEL}).kind).toBe('nearby');
    expect(ideaMatchLine({idea_id: 'radico', basis: 'IDEA_LINK'})).toEqual({kind: 'exact', text: 'From an idea, same contract'});
    expect(ideaMatchLine(null)).toBe(null);
  });
  it('the closed trade file shows the nearby label, and the exact match apart from it', () => {
    const near = renderWithQuery(<ClosedFileView row={ROW} now={NOW} error="" item={ITEM({idea_id: 'radico', basis: 'NEARBY_STRIKE', nearby_label: LABEL})} />);
    expect(near).toContain('data-match="nearby"');
    expect(near).toContain('other strike (4750)');
    const exact = renderWithQuery(<ClosedFileView row={ROW} now={NOW} error="" item={ITEM({idea_id: 'radico', basis: 'IDEA_LINK'})} />);
    expect(exact).toContain('data-match="exact"');
    expect(exact).not.toContain('Nearby strike');
  });
  it('the Day review card says a nearby strike was taken, not "you took this trade"', () => {
    const near = cardDetail(CARD({taken: true, words: 'you took this trade', match: {state: 'MATCHED', nearby_label: LABEL}}));
    expect(near.own).toBe(`Nearby strike: ${LABEL}`);
    const exact = cardDetail(CARD({taken: true, words: 'you took this trade', match: {state: 'MATCHED'}}));
    expect(exact.own).toBe('you took this trade');
  });
});
