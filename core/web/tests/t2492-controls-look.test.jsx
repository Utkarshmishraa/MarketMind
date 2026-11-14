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
    // owner 30 Oct: "few buttons have white background": every button and input button has the app's face too
    expect(css).toMatch(/:where\(button, input\[type='button'\], input\[type='submit'\], input\[type='reset'\]\)\s*\{[^}]*background:\s*var\(--panel2\)/);
  });
  it('the F&O ban list draws no inline colour or browser default: its own module classes and the shared button', () => {
    const html = renderToStaticMarkup(<BanListPanel missing open />);
    expect(html).not.toMatch(/style="/);
    expect(html).toContain('data-missing="true"');
    expect(html).toMatch(/<button type="submit" class="ui-btn"/);
  });
  // T-3380: the System / Checks button size (12 px text, no 32 px box) is the one control size config: no stylesheet keeps
  // its own control height (tests/t2971-control-size-config.test.js) and the browser spec t2971-control-size measures it.
});
