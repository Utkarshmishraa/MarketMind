// T-2492 leftovers (live check 30 Oct night, News / Backtest / Paper / System / Jobs at 1366 and 375): text boxes, dates,
// selects and textareas without a page rule (the F&O ban list's text box and date, Test a day's date and timeframe) were
// drawn by the browser (white face), and the System / Checks buttons were 14 px text in a 32 px box beside the 12 px
// .ui-btn. Fails on the old code: no shared rule for text controls, the ban list drew inline colours, and the module
// buttons kept their big padding. Behaviour (the rule exists at zero specificity, so a page's own control still wins),
// not pixels.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it, vi} from 'vitest';

vi.mock('@/hooks/query-core', () => ({useServedSchedule: () => null}));
const {default: BanListPanel} = await import('../components/BanListPanel.jsx');

const WEB = path.join(__dirname, '..');
const read = (rel) => readFileSync(path.join(WEB, rel), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
const rule = (css, sel) => css.match(new RegExp(`(?:^|\\})\\s*${sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*\\{([^}]*)\\}`))?.[1] ?? '';

describe('T-2492 every text control has the app look', () => {
  it('one zero-specificity rule for text boxes, dates, numbers, selects and textareas (not check boxes)', () => {
    const css = read('lib/ui-core/ui.css');
    const m = css.match(/:where\(input:not\(([^)]*)\), select, textarea\)\s*\{([^}]*)\}/);
    expect(m).not.toBeNull();
    expect(m[1]).toMatch(/\[type='checkbox'\]/);
    expect(m[1]).toMatch(/\[type='radio'\]/);
    expect(m[2]).toMatch(/background:\s*var\(--panel2\)/);
    expect(m[2]).toMatch(/color:\s*var\(--text\)/);
    expect(m[2]).toMatch(/font-size:\s*var\(--f12\)/);
    expect(css).toMatch(/:where\(input\[type='checkbox'\], input\[type='radio'\]\)\s*\{[^}]*accent-color/);
  });
  it('the F&O ban list draws no inline colour or browser default: its own module classes and the shared button', () => {
    const html = renderToStaticMarkup(<BanListPanel missing open />);
    expect(html).not.toMatch(/style="/);
    expect(html).toContain('data-missing="true"');
    expect(html).toMatch(/<button type="submit" class="ui-btn"/);
  });
  it('System and Checks buttons are the .ui-btn size (12 px text, no 32 px box)', () => {
    const sys = read('components/system/SystemScreens.module.css');
    for (const sel of ['.btn', '.btnDanger']) {
      const body = rule(sys, sel);
      expect(body, sel).toMatch(/font-size:\s*var\(--f12\)/);
      expect(body, sel).toMatch(/line-height:\s*18px/);
      expect(body, sel).not.toMatch(/padding:\s*[3-9]px/);
    }
    const scans = rule(read('components/system/ResearchOperations.module.css'), '.btn');   // T-2507: was System › Checks
    expect(scans).toMatch(/font-size:\s*var\(--f12\)/);
    expect(scans).not.toMatch(/min-height:\s*32px/);
  });
});
