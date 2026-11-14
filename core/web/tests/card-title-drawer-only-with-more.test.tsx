// @vitest-environment node
// Owner 30 Oct 2026: "clicking the header of cards opens the modal and the same data is again displayed there with no
// extra details". A card title opens a drawer only when the card has more than it shows (a detail view); such a title
// is a button the trader can click, a plain heading is not (owner: "how will user know when to click"). T-3380: checked
// on the rendered card, not on the stylesheet's text (the chevron's look is the shared stylesheet's, checked live).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import CardGrid, {titleOpensDrawer} from '../components/ui/CardGrid';
import {DrawerProvider} from '../components/ui/Drawer';

const draw = (card: object) => renderToStaticMarkup(<DrawerProvider><CardGrid label="Cards" cards={[{id: 'c', title: 'Biggest moves', body: 'rows', ...card}]} /></DrawerProvider>);
const titleOf = (html: string) => html.match(/<(button|h3)[^>]*class="ui-card-title"[^>]*>[^<]*<\/\1>/)?.[0] || '';

describe('card title and its drawer', () => {
  // owner 12 Nov 2026: a "more" part opens in place, so a popup of it only repeated the card
  it('opens a popup only for a card with a detail view, never for a "more" part alone', () => {
    expect(titleOpensDrawer({})).toBe(false);
    expect(titleOpensDrawer({detail: 'Basis and history'})).toBe(true);
    expect(titleOpensDrawer({full: 'Extra rows'} as never)).toBe(false);
  });
  it('a card with a detail view draws its title as a button that says it opens the details', () => {
    const title = titleOf(draw({detail: 'Basis and history'}));
    expect(title).toMatch(/^<button type="button" class="ui-card-title"[^>]*title="Open the details"[^>]*>Biggest moves<\/button>$/);
    expect(title).not.toContain('data-plain');
  });
  it('a card without one draws a plain heading: not a button, marked plain (no chevron, normal cursor)', () => {
    for (const card of [{}, {full: 'Extra rows'}]) {
      const title = titleOf(draw(card));
      expect(title).toMatch(/^<h3 class="ui-card-title" data-plain=""[^>]*>Biggest moves<\/h3>$/);
    }
  });
});
