// Owner 19 Nov 2026 ("this section is flickering too hard", News > Insights, the per-index mood cards in the card grid).
// Root cause (found live): not the grid. The served read of GET /api/ideas/mood/insights flipped between a full model
// (watch names, news flow, 32 company reads) and a bare one every poll, because the ideas service cached a missed ai
// read as "nothing" (core/ideas/tests/test_mood_service.py: a failed ai read keeps the last good answer). The page then
// drew 19 cards, then 11, then 19. These tests pin the web half: the grid and the page model add nothing of their own
// to a refetch. The same data again draws the same cards in the same order with the same keys, a one-pixel wobble in
// a measured card height (text rounding) moves no card to another column, and the same heights always give the same
// places. Behaviour only; heights are like the ones measured on the live page, values from layout.json.
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {levelColumns, placeCards} from '../lib/ui-core/breakpoint';
import {insightsCards} from '../components/mood/insights-model';

const GAP = LAYOUT.gap;
const RULES = LAYOUT.grid;
const FILL = {fillMax: RULES.fillMax, moveCost: RULES.moveCost, holeMax: RULES.holeMax};

const part = (key, reading) => ({key, name: key, reading, reason: '', facts: {}});
const mood = (symbol, readings) => ({symbol, market_closed: true, as_of_label: 'As of the close, Thu 19 Nov', chip: 'Market mood: Mixed',
  parts: ['positioning', 'breadth', 'volatility', 'cues', 'news'].map((k, i) => part(k, readings[i])),
  record: {label: {measured: false, text: 'Not measured yet'}, parts: {}}, against: ['volatility']});
const stock = symbol => ({symbol, parts: [{...part('breadth', 2), reason: 'market backdrop: 60 of 100 up'}, {...part('volatility', -1), reason: 'market backdrop: India VIX 13'},
  {...part('news', 1), facts: {stories: 2, by_class: {RESULTS: 2}, tone: {POSITIVE: 2}, window_hours: 24}, source: 'Feed', read_label: 'read at 10:00'}],
  against: [], record: {parts: {}}});
const model = () => ({
  indices: ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'BANKEX'].map((s, i) => mood(s, [i % 3 - 1, 2, -1, null, null])),
  stocks: ['ABB', 'BAJAJ-AUTO', 'BAJAJFINSV', 'BANKBARODA', 'BANKINDIA', 'BLUESTARCO', 'BOSCHLTD'].map(stock),
  extracted: [], news_flow: {stories: 40, window_hours: 24, by_category: {COMPANY: 30, MACRO: 10}, tone: {}}, watch_names: 'OK',
});

describe('News > Insights draws the same page for the same read', () => {
  it('the same model gives the same card ids in the same order (keys never depend on the read time or on a new object)', () => {
    const a = insightsCards(model(), {positions: ['ABB'], holdings: [], ideas: []});
    const b = insightsCards(JSON.parse(JSON.stringify(model())), {positions: ['ABB'], holdings: [], ideas: []});
    expect(b.map(c => c.id)).toEqual(a.map(c => c.id));
    expect(new Set(a.map(c => c.id)).size).toBe(a.length);
    expect(a.map(c => c.id).every(id => /^[a-z0-9-]+$/i.test(id))).toBe(true);
    expect(JSON.stringify(b)).toBe(JSON.stringify(a));
  });

  it('the index mood cards keep their place when only the company cards change', () => {
    const a = insightsCards(model(), {}).map(c => c.id).filter(id => id.startsWith('mood-'));
    const withMine = insightsCards(model(), {positions: ['BOSCHLTD'], holdings: ['ABB'], ideas: []}).map(c => c.id).filter(id => id.startsWith('mood-'));
    expect(withMine).toEqual(a);
  });
});

// heights like the live page (px), in reading order: backdrop, your names, 7 company cards, 6 index cards, news flow, filings
const HEIGHTS = [118, 233, 142, 188, 188, 142, 164, 142, 188, 172, 172, 172, 172, 172, 172, 112, 285];

const place = (hs, cols, keep = null) => {
  const planned = placeCards(hs, hs.map(() => 1), cols, GAP, RULES).places;
  return levelColumns(planned, hs, cols, GAP, {move: true, ...FILL, keep, stayCost: RULES.stayCost}).places;
};
const endsOf = (places, hs) => {
  const ends = new Array(Math.max(...places.map(p => p.col)) + 1).fill(0);
  places.forEach((p, i) => { ends[p.col] = Math.max(ends[p.col], p.top + hs[i] + GAP); });
  return ends;
};

describe('the grid adds no flicker of its own', () => {
  for (const cols of [2, 3, 4]) {
    it(`${cols} columns: the same heights always give the same places`, () => {
      const first = place(HEIGHTS, cols).map(p => `${p.col}:${Math.round(p.top)}`);
      for (let i = 0; i < 5; i += 1) expect(place(HEIGHTS.slice(), cols).map(p => `${p.col}:${Math.round(p.top)}`)).toEqual(first);
    });

    it(`${cols} columns: a wobble of a few pixels in one card's measured height, fed back every time, moves no card to another column`, () => {
      const base = place(HEIGHTS, cols).map(p => p.col);
      let moved = 0;
      HEIGHTS.forEach((_, at) => {
        for (const d of [-3, -2, -1, 1, 2, 3, 17]) {   // text rounding, a chip arriving, one more line of text
          const hs = HEIGHTS.slice(); hs[at] += d;
          place(hs, cols, base).forEach((p, i) => { if (p.col !== base[i]) moved += 1; });
        }
      });
      expect(moved).toBe(0);
    });
  }

  it('a real change still regroups: a card that grows a whole column takes the columns apart again', () => {
    const cols = 3;
    const base = place(HEIGHTS, cols);
    const hs = HEIGHTS.slice(); hs[2] += 600;
    const kept = place(hs, cols, base.map(p => p.col));
    const fresh = place(hs, cols);
    const spread = (pl) => { const e = endsOf(pl, hs); return Math.max(...e) - Math.min(...e); };
    expect(spread(kept)).toBeLessThanOrEqual(spread(fresh) + RULES.stayCost);
  });
});
