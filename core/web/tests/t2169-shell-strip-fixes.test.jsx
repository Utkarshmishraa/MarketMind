// T-2169 (live 29 Oct 07:15, phones and desktop): the status strip's "?" drew as a large white disc over the index row,
// the phone page menu showed a grey scrollbar, and the Dashboard's KPI swipe hint covered the "Desk" section tab.
// Behaviour checks on a fixed clock and mocked status; no pixels.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/dashboard', useRouter: () => ({push: () => {}})}));

import StatusChips from '../components/shell/StatusChips.jsx';   // owner 4 Nov 2026: the "?" moved with the chips to the header

const NOW = Date.parse('2026-10-29T11:00:00+05:30');
const css = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8');
const SHELL_CSS = css('../components/shell/Shell.module.css');
/** The declarations of the first rule whose selector list is exactly `selector` (inside any media block). */
const rule = (src, selector) => {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const m = src.match(new RegExp(`(?:^|[}\\n])\\s*${esc}\\s*\\{([^}]*)\\}`));
  return m ? m[1] : null;
};

// T-3410 (owner 12 Nov 2026): the status "?" became the Status button, a chip with words ("2 to check"), never a white disc
describe('T-2169 the status details open from a chip with words, never a painted disc', () => {
  const html = renderToStaticMarkup(<StatusChips status={null} now={NOW} risk={null} />);
  const button = html.match(/<button[^>]*data-control="status-why"[^>]*>(.*?)<\/button>/);

  it('the button carries no ui-q face and says its state in words', () => {
    expect(button).not.toBeNull();
    expect(button[0]).not.toMatch(/\bui-q\b/);
    expect(button[1]).toMatch(/^(\d+ to check|All OK|…)$/);
  });

  it('the button has no browser face: the plain chip look', () => {
    expect(button[0]).toMatch(/class="[^"]*\bui-plain\b/);
    expect(rule(SHELL_CSS, '.chipBtn')).toMatch(/background:\s*none/);
  });
});

describe('T-2169 no visible scrollbar under the page menu, page tabs or index row', () => {
  it('the one row of pages and tabs swipes but draws no scrollbar (T-3410: every width)', () => {
    const navs = rule(SHELL_CSS, '.navs');
    expect(navs).toMatch(/overflow-x:\s*auto/);
    expect(navs).toMatch(/scrollbar-width:\s*none/);
    expect(rule(SHELL_CSS, '.navs::-webkit-scrollbar')).toMatch(/display:\s*none/);
  });

  it('no shell rule draws a thin scrollbar', () => {
    expect(SHELL_CSS).not.toMatch(/scrollbar-width:\s*thin/);
    // T-2767: the index row wraps inside the strip (T-2764) and never scrolls, so it has no scrollbar to hide
    expect(rule(SHELL_CSS, '.ticker')).toMatch(/overflow:\s*hidden/);
    expect(SHELL_CSS).not.toMatch(/\.ticker[^{]*\{[^}]*overflow-x:\s*auto/);
  });
});
