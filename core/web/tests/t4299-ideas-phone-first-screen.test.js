// T-4299 (phone review 20 Nov 2026): the first screen of Ideas holds the ideas (Act now / Watch), not the owner-only
// Channel ideas card, and the floating Ask button never covers the last line. Fails on the old code: the card came first
// and the phone page ended flush with the viewport.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const read = (...p) => fs.readFileSync(path.join(__dirname, '..', ...p), 'utf8');

describe('T-4299 Ideas on a phone', () => {
  it('draws the ideas before the Channel ideas card', () => {
    const page = read('app', 'ideas', 'page.jsx');
    expect(page.indexOf('<DeskView />')).toBeGreaterThan(-1);
    expect(page.indexOf('<DeskView />')).toBeLessThan(page.indexOf('<ChannelIdeas />'));
  });
  it('leaves room under the last line for the Ask button, in the phone query only', () => {
    const css = read('components', 'desk', 'DeskView.module.css');
    const phone = css.slice(css.indexOf('@media (max-width: 599px)'));
    expect(phone).toMatch(/\.root\s*\{\s*padding-bottom: calc\(var\(--touch-target\)/);
  });
});
