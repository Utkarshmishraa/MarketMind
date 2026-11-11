// @vitest-environment node
// Owner 30 Oct 2026: "clicking the header of cards opens the modal and the same data is again displayed there with no
// extra details". A card title opens a drawer only when the card has more than it shows (detail or full); such a
// title carries a chevron, a plain heading none (owner: "how will user know when to click").
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {titleOpensDrawer} from '../components/ui/CardGrid';

const css = readFileSync(fileURLToPath(new URL('../lib/ui-core/ui.css', import.meta.url)), 'utf8');

describe('card title and its drawer', () => {
  // owner 12 Nov 2026: a "more" part opens in place, so a popup of it only repeated the card
  it('opens a popup only for a card with a detail view, never for a "more" part alone', () => {
    expect(titleOpensDrawer({})).toBe(false);
    expect(titleOpensDrawer({detail: 'Basis and history'})).toBe(true);
    expect(titleOpensDrawer({full: 'Extra rows'} as never)).toBe(false);
  });
  it('marks a drawer-opening title with a chevron and keeps a plain heading without one', () => {
    expect(css).toMatch(/\.ui-card-title:not\(\[data-plain\]\)::after\s*\{[^}]*content:\s*" ›"/);
    expect(css).toMatch(/\.ui-card-title\[data-plain\]\s*\{[^}]*cursor:\s*default/);
  });
});

// owner 30 Oct: "few buttons have white background" - every button has the app's look at zero specificity
describe('buttons never fall back to the browser white face', () => {
  it('styles every button, input button and submit through one :where() rule with the .ui-btn colours', () => {
    expect(css).toMatch(/:where\(button, input\[type='button'\], input\[type='submit'\], input\[type='reset'\]\)\s*\{[^}]*background:\s*var\(--panel2\)/);
  });
});
