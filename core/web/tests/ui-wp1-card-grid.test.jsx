// @vitest-environment node
// UI refinement X3 / X20 (review of 16 Nov 2026): about 20 cards scrolled inside (layout.json bodyMaxVh on every card),
// and empty cards ("No rounds yet", GTT plan vs you, Multi-leg packages) took grid slots. Now only a card marked scroll
// (an unbounded list) keeps the inner scroll and the grid gathers empty cards into one "Nothing yet" line after the
// cards. Fails on the old code: no data-scroll, empty cards were drawn in the grid.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import CardGrid from '../components/ui/CardGrid';
import {DrawerProvider} from '../components/ui/Drawer';

const grid = cards => renderToStaticMarkup(<DrawerProvider><CardGrid label="AI: cards" cards={cards} /></DrawerProvider>);

describe('UI refinement X20: empty cards leave the grid', () => {
  it('an empty card is named in one "Nothing yet" line after the grid, not drawn as a card', () => {
    const html = grid([{id: 'a', title: 'Local model', body: 'Ready'}, {id: 'rounds', title: 'Training rounds', body: 'No rounds yet', empty: true},
      {id: 'pk', title: 'Multi-leg packages', body: 'none', empty: true}]);
    expect(html).toContain('data-card="a"');
    expect(html).not.toContain('data-card="rounds"');
    expect(html).toMatch(/data-grid-empty="">Nothing yet: Training rounds · Multi-leg packages</);
    expect(html.indexOf('data-grid-empty')).toBeGreaterThan(html.indexOf('class="ui-grid"'));
  });

  it('no line when every card has something to show', () => {
    expect(grid([{id: 'a', title: 'A', body: 'x'}])).not.toContain('data-grid-empty');
  });
});

describe('UI refinement X3: only an unbounded list scrolls inside its card', () => {
  it('a card marked scroll carries data-scroll; the others grow', () => {
    const html = grid([{id: 'lines', title: 'All lines', body: 'l', scroll: true}, {id: 'b', title: 'B', body: 'b'}]);
    expect(html).toMatch(/data-card="lines"[^>]*data-scroll=""/);
    expect(html).not.toMatch(/data-card="b"[^>]*data-scroll/);
  });
});
