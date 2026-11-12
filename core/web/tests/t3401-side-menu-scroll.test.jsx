// T-3401 (owner 12 Nov 2026 20:10): (1) every side menu scrolls on its own while the detail beside it stays in view, so a
// card picked low in the list shows its details without scrolling back up: one shared class (lib/ui-core/ui.css
// .ui-side-scroll) on PageLayout's list column (Desk, Trades, Backtest day review) and the Charts rail; (2) a side-menu
// card never runs outside its box; (3) the trade file has no My stop / Targets / Exit at form. Behaviour, not pixels.
import fs from 'node:fs';
import path from 'node:path';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';
import PageLayout from '../components/ui/PageLayout.tsx';
import {SideNav} from '../components/ui/SideNav.tsx';

vi.mock('next/navigation', () => ({usePathname: () => '/personal-trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {OpenFile} = await import('../components/trades/TradeFile.jsx');
const lib = await import('../lib/personal-trades.js');

const read = rel => fs.readFileSync(path.resolve(__dirname, rel), 'utf8');
const nocomment = css => css.replace(/\/\*[\s\S]*?\*\//g, '');
const ui = nocomment(read('../lib/ui-core/ui.css'));
/** the declarations of the first rule whose selector list names `selector` (outside media queries first) */
const ruleOf = (css, selector) => {
  for (const [, sel, body] of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) if (sel.split(',').map(x => x.trim()).includes(selector)) return body;
  return '';
};

describe('T-3401 the side menu scrolls on its own; the detail stays in view', () => {
  it('PageLayout puts the side menu in the shared scrolling pane beside the detail column', () => {
    const html = renderToStaticMarkup(<PageLayout label="Trades" list={<SideNav label="Trades list">rows</SideNav>}><p>detail</p></PageLayout>);
    expect(html).toMatch(/<div class="ui-content" data-list="side"><div class="ui-list ui-side-scroll" role="region" aria-label="Trades: list"><nav class="ui-side"/);
    expect(html).toMatch(/<div class="ui-main"><p>detail<\/p><\/div>/);
  });
  it('the pane and the detail each scroll inside the visible page, sticky at its top; the shell never undoes it', () => {
    for (const sel of ['.ui-side-scroll', '.ui-content[data-list] > .ui-main']) {
      const body = ruleOf(ui, sel);
      expect(body, sel).toMatch(/position:\s*sticky/);
      expect(body, sel).toMatch(/top:\s*0/);
      expect(body, sel).toMatch(/max-height:\s*var\(--ui-scroller-h/);
      expect(body, sel).toMatch(/overflow-y:\s*auto/);
      expect(body, sel).toMatch(/min-height:\s*0/);
    }
    // fails on the old CSS: the shell made the list column grow with its rows, so the page (not the list) scrolled
    expect(nocomment(read('../components/shell/Shell.module.css'))).not.toMatch(/\.ui-list\)?\s*\{[^}]*overflow:\s*visible/);
    // the Desk's banner and KPI line sit above a template that fills the rest of the page
    const desk = nocomment(read('../components/desk/DeskView.module.css'));
    expect(desk).toMatch(/\.root \{[^}]*height:\s*100%[^}]*grid-template-rows:\s*auto auto minmax\(0, 1fr\)/);
    expect(desk).toMatch(/\.root > :global\(\.ui-page\) \{\s*grid-row:\s*3/);
    // one column (phone) keeps the natural page flow
    const phone = ui.slice(ui.indexOf('@media (max-width: 599px)'));
    expect(phone).toMatch(/\.ui-side-scroll, \.ui-content\[data-list\] > \.ui-main \{[^}]*position:\s*static[^}]*overflow:\s*visible/);
  });
  it('a side-menu card keeps its words inside: rows shrink to the menu and state lines wrap', () => {
    expect(ruleOf(ui, '.ui-side-item')).toMatch(/min-width:\s*0[^}]*max-width:\s*100%[^}]*overflow-wrap:\s*break-word/);
    expect(ruleOf(ui, '.ui-side .ui-state')).toMatch(/white-space:\s*normal/);
  });
});

describe('T-3401 the trade file has no My stop / Targets / Exit at form', () => {
  const ROW = {id: 'o1', name: 'Nifty Nov 24500 call (simulated)', side: 'BUY', qty: 150, entry: 100, now: {price: 110, word: 'live'},
    pnl: 1500, pnl_pct: 10, stop: 92, target: 120, opened_at: '2026-11-06T09:40:00+05:30', word: 'hold', plan: {stop: 92, targets: [120], exit_at: '15:10'}};
  it('an open position renders no plan form, no inputs and no Save plan', () => {
    const html = renderWithQuery(<OpenFile row={ROW} now={Date.parse('2026-11-06T11:00:00+05:30')} />);
    expect(html).toContain('data-testid="open-file"');
    expect(html).not.toMatch(/data-testid="set-stop"|Save plan|<input|<form/);
  });
  it('the form, its write helper and its page hook are gone', () => {
    expect(fs.existsSync(path.resolve(__dirname, '../components/trades/SetStopForm.jsx'))).toBe(false);
    expect(lib.setPersonalPlan).toBeUndefined();
    expect(read('../hooks/useTradesView.ts')).not.toMatch(/setPlan|setPersonalPlan/);
  });
});
