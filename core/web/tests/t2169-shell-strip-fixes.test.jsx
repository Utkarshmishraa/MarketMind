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
/** The text of one @media block that starts with `head`. */
const mediaBlock = (src, head) => {
  const at = src.indexOf(head);
  if (at < 0) return '';
  let depth = 0;
  for (let i = src.indexOf('{', at); i < src.length; i += 1) {
    if (src[i] === '{') depth += 1;
    else if (src[i] === '}' && --depth === 0) return src.slice(at, i + 1);
  }
  return '';
};

describe('T-2169 the status strip "?" is a small themed mark, not a painted button', () => {
  const html = renderToStaticMarkup(<StatusChips status={null} now={NOW} risk={null} />);
  const button = html.match(/<button[^>]*data-control="status-why"[^>]*>(.*?)<\/button>/);

  it('the button carries no ui-q face; the ? mark is an inner ui-q span', () => {
    expect(button).not.toBeNull();
    expect(button[0]).not.toMatch(/class="[^"]*\bui-q\b[^"]*"[^>]*data-control="status-why"/);
    expect(button[1]).toMatch(/^<span class="ui-q" aria-hidden="true">\?<\/span>$/);
  });

  it('the button itself is never painted: no browser face, border or padding', () => {
    const why = rule(SHELL_CSS, '.why');
    expect(why).not.toBeNull();
    expect(why).toMatch(/background:\s*none/);
    expect(why).toMatch(/border:\s*0/);
    expect(why).toMatch(/padding:\s*0/);
  });
});

describe('T-2169 no visible scrollbar under the narrow-screen menu, page tabs or index row', () => {
  const narrow = mediaBlock(SHELL_CSS, '@media (max-width: 1279px)');

  it('the page menu and the page tabs still swipe but draw no scrollbar', () => {
    const nav = rule(narrow, '.nav');
    expect(nav).toMatch(/overflow-x:\s*auto/);
    expect(nav).toMatch(/scrollbar-width:\s*none/);
    expect(rule(narrow, '.bar :global(.ui-tabs)')).toMatch(/scrollbar-width:\s*none/);
    expect(rule(narrow, '.nav::-webkit-scrollbar, .bar :global(.ui-tabs)::-webkit-scrollbar')).toMatch(/display:\s*none/);
  });

  it('no shell rule draws a thin scrollbar', () => {
    expect(SHELL_CSS).not.toMatch(/scrollbar-width:\s*thin/);
    // T-2767: the index row wraps inside the strip (T-2764) and never scrolls, so it has no scrollbar to hide
    expect(rule(SHELL_CSS, '.ticker')).toMatch(/overflow:\s*hidden/);
    expect(SHELL_CSS).not.toMatch(/\.ticker[^{]*\{[^}]*overflow-x:\s*auto/);
  });
});
