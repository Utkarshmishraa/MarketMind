// T-3950 (phone, 17 Nov 2026: the floating "?" button covered a row's date on News): on a phone the button steps out of
// the way while the page scrolls down and returns on scrolling up or at the top. The rule is pure (lib/scroll-away);
// the button draws the state as data-away, and the CSS moves it only inside the phone media query. Fails on the old
// code: no such rule, the button always covered the rows. No clock, no browser.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {renderWithQuery} from './support/render-query';
import {AWAY_STEP_PX, AWAY_TOP_PX, nextAway} from '../lib/scroll-away';
import AskButton from '../components/ask/AskButton';

const run = ys => ys.reduce((state, y) => nextAway(state, y), {y: 0, away: false});

describe('T-3950 the Ask button steps out of the way while scrolling down', () => {
  it('stays when the page is at the top, goes while scrolling down, returns on scrolling up', () => {
    expect(run([0, 10, AWAY_TOP_PX]).away).toBe(false);                 // the top zone: always shown
    expect(run([40, 120, 300]).away).toBe(true);                         // scrolling down
    expect(run([40, 120, 300, 300 - AWAY_STEP_PX]).away).toBe(false);    // an upward step brings it back
    expect(run([300, 20]).away).toBe(false);                             // back at the top
  });
  it('a small wobble changes nothing', () => {
    const down = run([100, 300]);
    expect(nextAway(down, 300 - AWAY_STEP_PX + 1)).toEqual(down);
    expect(nextAway(down, NaN)).toEqual(down);
  });
  it('the button is drawn shown, with the state on an attribute', () => {
    const html = renderWithQuery(<AskButton subject="NIFTY" />);
    expect(html).toContain('data-testid="ask-button"');
    expect(html).not.toContain('data-away');
  });
  it('the CSS moves it out only in the phone query, and not at wider screens', () => {
    const css = fs.readFileSync(path.join(__dirname, '..', 'components', 'ask', 'AskMarketMind.module.css'), 'utf8');
    const phone = css.slice(css.indexOf('@media (max-width: 599px)'));
    expect(phone).toMatch(/\.fab\[data-away='true'\]\s*\{\s*transform: translateY/);
    expect(css.slice(0, css.indexOf('@media (max-width: 599px)'))).not.toMatch(/data-away/);
  });
});
