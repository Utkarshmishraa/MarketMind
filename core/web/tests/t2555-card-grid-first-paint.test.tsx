// T-2555 (the shared blocker of the six page loading tickets T-2555..T-2565): the card grid drew NO card until it knew the
// browser width, so no page could show its cards' titles and loading skeletons on the first paint (server render and
// hydration). Now the grid draws every card in the CSS flow before the width is known and, when the width arrives, keeps
// each card where that flow drew it and, as heights change, in its column (breakpoint flowPlaces / keepFlow). Fails on the old
// code: the server HTML had no card and the first measured placement re-packed the cards (placeCards), moving card 4 up.
// Behaviour only: the server render and mocked boxes, no pixels of a real browser.
// @vitest-environment node
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {renderToString} from 'react-dom/server';
import CardGrid from '../components/ui/CardGrid';
import {DrawerProvider} from '../components/ui/Drawer';
import Loading from '../components/ui/Loading';
import {flowPlaces, keepFlow, placeCards} from '../lib/ui-core/breakpoint';

const GAP = 8;
const TRACK = 300;
// three columns; row 1 has a 300 px card, so the CSS flow starts row 2 at 308 (placeCards would put card 4 at 108)
const FLOW: Record<string, {left: number; top: number; height: number}> = {
  a: {left: 0, top: 0, height: 100},
  b: {left: TRACK + GAP, top: 0, height: 300},
  c: {left: 2 * (TRACK + GAP), top: 0, height: 150},
  d: {left: 0, top: 308, height: 120},
};
const CARDS = Object.keys(FLOW).map((id) => ({id, title: `Card ${id.toUpperCase()}`, body: <Loading label={`Loading ${id}`} />}));
const tree = <DrawerProvider><CardGrid label="Test cards" cards={CARDS} /></DrawerProvider>;

describe('T-2555 the card grid before the width is known', () => {
  it('the server render (and the hydration render) draws every card with its title and the shared loading skeleton', () => {
    const html = renderToString(tree);
    expect(html).toContain('data-grid-flow="css"');
    const cards = html.split('<article').slice(1);
    expect(cards).toHaveLength(CARDS.length);
    CARDS.forEach((c, i) => {
      expect(cards[i]).toContain(`data-card="${c.id}"`);
      expect(cards[i]).toContain(c.title);
      // the body holds the shared skeleton (role status, aria-busy), never an empty box
      expect(cards[i]).toMatch(/data-card-body=""[^>]*>\s*<div[^>]*role="status"[^>]*aria-busy="true"[^>]*data-ui="loading"/);
    });
  });

  it('when the width arrives each card stays where the CSS flow drew it (same column and top); later it keeps its column', () => {
    const ids = Object.keys(FLOW);
    const boxes = ids.map((id) => FLOW[id]);
    const heights = boxes.map((b) => b.height);
    const read = flowPlaces(boxes, ids.map(() => 1), [TRACK, TRACK, TRACK], GAP)!;
    const flow = {cols: read.cols, ids, heights, places: read.places};
    const kept = keepFlow(flow, 3, ids, heights);
    expect(kept?.map((p) => [p.col, p.top])).toEqual([[0, 0], [1, 0], [2, 0], [0, 308]]);   // the flow's row 2
    expect(placeCards(heights, [], 3, GAP).places[3].top).toBe(108);   // what the old first placement did: card D jumped up
    // the grid uses the kept places before placeCards, and records the flow while the width is unknown
    const src = readFileSync(path.join(__dirname, '..', 'components/ui/CardGrid.tsx'), 'utf8');
    expect(src).toMatch(/let kept(: [^=]+)? = keepFlow\(flow\.current, cols,/);
    expect(keepFlow(flow, 3, ids, heights.map((h) => h + 40), GAP)?.map((p) => p.col)).toEqual([0, 1, 2, 0]);   // never across
    expect(src).toMatch(/const planned(: [^=]+)? = placeCards\(heights,[\s\S]*?const places = levelColumns\(kept \|\| planned, heights, cols, gap, \{move: !kept, fillMax: LAYOUT\.grid\.fillMax(?:, elastic)?(?:,\s*moveCost: LAYOUT\.grid\.moveCost, holeMax: LAYOUT\.grid\.holeMax, pinned(?:, keep, stayCost: LAYOUT\.grid\.stayCost)?)?\}\)/);   // X1: a kept flow is only filled, never moved   // T-3663: kept only at the rule's widths   // T-3948: fill bounded
    expect(src).toMatch(/if \(!cols\) \{[\s\S]*?flowPlaces\(/);
  });
});

describe('T-2555 flowPlaces / keepFlow', () => {
  it('reads each card\'s column and top from the flow; keeps them only for the same cards, columns and heights', () => {
    const flow = flowPlaces([{left: 0, top: 0}, {left: 308, top: 0}, {left: 616, top: 0}, {left: 0, top: 307.6}], [1, 1, 1, 2], [300, 300, 300], GAP);
    expect(flow).toEqual({cols: 3, places: [{col: 0, top: 0, w: 1}, {col: 1, top: 0, w: 1}, {col: 2, top: 0, w: 1}, {col: 0, top: 308, w: 2}]});
    expect(flowPlaces([{left: 0, top: 0}], [2], [352], GAP)?.places).toEqual([{col: 0, top: 0, w: 1}]);   // a phone: one column
    expect(flowPlaces([{left: 0, top: 0}], [1], ['repeat(3, 1fr)' as unknown as number], GAP)).toBeNull();
    const kept = {cols: 3, ids: ['a', 'b'], heights: [100, 300], places: flow!.places.slice(0, 2)};
    expect(keepFlow(kept, 3, ['a', 'b'], [100, 300])).toBe(kept.places);
    // data arrived (a height changed): each card stays in its flow column, one gap under the card above it there
    expect(keepFlow(flow ? {cols: 3, ids: ['a', 'b', 'c', 'd'], heights: [100, 300, 150, 120], places: flow.places} : null, 3, ['a', 'b', 'c', 'd'], [100, 280, 150, 120], GAP))
      .toEqual([{col: 0, top: 0, w: 1}, {col: 1, top: 0, w: 1}, {col: 2, top: 0, w: 1}, {col: 0, top: 288, w: 2}]);   // the wide card under the lower of its two columns
    expect(keepFlow(kept, 2, ['a', 'b'], [100, 300])).toBeNull();
    expect(keepFlow(kept, 3, ['b', 'a'], [100, 300])).toBeNull();
    // equal skeleton heights: the flow and placeCards agree (the usual first paint)
    const eq = placeCards([90, 90, 90, 90], [], 3, GAP).places;
    expect(eq[3]).toEqual({col: 0, top: 98, w: 1});
  });
});

// T-2875 (live 5 Nov: no act now / watch words on any page): every card says its urgency in the one word set
// (lib/urgency.ts URGENCY_WORDS) from the first paint; an info card says nothing. Old code: no word was drawn.
describe('T-2875 the urgency word on every card', () => {
  it('act and watch cards say Act now / Watch; an info card says nothing', () => {
    const cards = [{id: 'a', title: 'A', urgency: 'act' as const, body: 'x'}, {id: 'w', title: 'W', urgency: 'watch' as const, body: 'x'},
      {id: 'i', title: 'I', urgency: 'info' as const, body: 'x'}];
    const html = renderToString(<DrawerProvider><CardGrid label="Urgency" cards={cards} /></DrawerProvider>);
    const [a, w, i] = html.split('<article').slice(1);
    expect(a).toMatch(/class="ui-urgency" data-urgency="act"[^>]*>Act now</);
    expect(w).toMatch(/class="ui-urgency" data-urgency="watch"[^>]*>Watch</);
    expect(i).not.toContain('ui-urgency');
  });
});
