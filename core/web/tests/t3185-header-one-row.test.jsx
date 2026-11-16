// T-3185 (owner 7 Nov, Trades on a laptop): from 1280 the header is one row, the index strip one line, the Trades list
// starts high and its words wrap rather than cut. Behaviour here: which words each chip keeps, that the full words stay,
// that the fold's widths in the CSS are the one config's, that a folded advisory keeps every server word. What the row
// actually measures in a browser is tests/e2e/t1170-shell-fit.spec.ts. Fails on the old code: no chipShortWords, no
// data-short, no advisoryParts, no header.fold rules. Mocked inputs, no clock.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {chipShortWords} from '../components/shell/market-panel.js';
import StatusChips from '../components/shell/StatusChips.jsx';
import Strip from '../components/shell/Strip.jsx';
import {changeCell} from '../components/shell/MarketPanel.jsx';
import {LAYOUT} from '../lib/ui-layout.js';

vi.mock('next/link', () => ({default: ({href, prefetch: _prefetch, children, ...rest}) => <a href={href} {...rest}>{children}</a>}));

const read = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8');
const shortOf = (over) => chipShortWords({session: {text: 'CLOSED'}, kite: {text: 'Dev PC', short: 'Dev PC'}, ...over});

describe('T-3185 the words a chip keeps in the one row', () => {
  it('session: the time left in session, otherwise the phase', () => {
    expect(shortOf({session: {text: 'IN SESSION · 3 h 19 min left'}}).phase).toBe('3 h 19 min left');
    expect(shortOf({session: {text: 'CLOSED · opens in 14 h'}}).phase).toBe('CLOSED');
    expect(shortOf({session: {text: 'PRE-OPEN · opens in 9 min'}}).phase).toBe('PRE-OPEN');
  });
  it('Kite: the accounts\' marks without the time (T-3410); one account keeps its short reading', () => {
    expect(shortOf({kite: {text: 'Kite A ✓ B ✓ until 06:00', short: 'Kite A✓ B✓'}}).kite).toBe('Kite A✓ B✓');
    expect(shortOf({kite: {text: 'Kite OK until 06:00', short: 'Kite OK'}}).kite).toBe('Kite OK');
    // T-3410: Data, Ready and Open risk left the row for the Status popover, so they have no short words
    expect(Object.keys(shortOf({}))).toEqual(['phase', 'kite']);
  });
  it('every chip in the row keeps its full words in the page and its title, with the short words beside them', () => {
    const html = renderToStaticMarkup(<StatusChips status={{}} now={NaN} risk={null} />);
    for (const chip of ['phase', 'kite']) {
      const tag = new RegExp(`<[^>]*data-chip="${chip}"[^>]*>`).exec(html)?.[0] || '';
      expect(tag, chip).toMatch(/data-short="[^"]+"/);
      expect(tag, chip).toMatch(/data-short-rank="[12]"/);
      expect(tag, chip).toMatch(/title="[^"]+"/);
    }
    expect(html).toContain('Session …');   // the element's own text is the full words
  });
  it('a page link keeps its name when only its icon is drawn', () => {
    const html = renderToStaticMarkup(<Strip pages={[{href: '/charts', label: 'Charts', icon: 'pulse', desc: 'Charts: one chart'}]} tabs={[]} now={NaN} pollMs={1000} density="normal" />);
    expect(html).toMatch(/<a[^>]*aria-label="Charts"[^>]*title="Charts: one chart"/);
  });
  it('the change keeps its sign and tone when its arrow gives way, and reads the same in the page', () => {
    const html = renderToStaticMarkup(<span>{changeCell('▲ +2.01%')}</span>);
    expect(html.replace(/<[^>]+>/g, '')).toBe('▲ +2.01%');
    expect(html).toMatch(/<span[^>]*>▲ <\/span>\+2\.01%/);
    expect(changeCell('—')).toBe('—');
  });
});

describe('T-3185 the one config holds the widths', () => {
  const css = read('../components/shell/Shell.module.css').replace(/\s+/g, ' ');
  const {oneRowFrom, few, tight} = LAYOUT.header.fold;
  it('each fold step in the CSS applies below the width layout.json names', () => {
    const between = (from, below) => `@media (min-width: ${from}px) and (max-width: ${below - 1}px)`;
    expect(css).toContain(`${between(oneRowFrom, few.shortMost)} { .bar [data-short-rank='1']`);
    expect(css).toContain(`${between(few.shortMost, tight.shortMost)} { .bar[data-fit='tight'] [data-short-rank='1']`);
    expect(css).toContain(`${between(oneRowFrom, few.shortAll)} { .bar [data-short-rank='2']`);
    expect(css).toContain(`${between(few.shortAll, tight.shortAll)} { .bar[data-fit='tight'] [data-short-rank='2']`);
    expect(css).toContain(`${between(few.navIcons, few.navWords)} { .bar:not([data-fit='tight']) .link > svg`);
    expect(css).toContain(`${between(oneRowFrom, few.navIcons)} { .bar:not([data-fit='tight']) .link:not([aria-current='page']) > span`);
    expect(css).toContain(`${between(tight.navIcons, tight.navWords)} { .bar[data-fit='tight'] .link > svg`);
    expect(css).toContain(`${between(oneRowFrom, tight.navIcons)} { .bar[data-fit='tight'] .link:not([aria-current='page']) > span`);
    expect(css).toContain(`@media (max-width: ${oneRowFrom - 1}px) {`);   // below it: the two-row layout
    expect(css).not.toMatch(/\.brand\b/);   // T-3410: the app's name is the browser tab's title, not a header item
  });
  it('the short room covers the usual short words, so an answer arriving moves nothing in the row', () => {
    const usual = {phaseShort: '3 h 19 min left', kiteShort: 'Kite A✓ B✓'};
    for (const [key, words] of Object.entries(usual)) expect(LAYOUT.header.chipCh[key], key).toBeGreaterThanOrEqual(Math.ceil(words.length * 0.8) + 2);   // T-3208: + the chip's 14 px side padding (about 2 ch)
  });
  it('the short chips reserve their own room in the generated tokens', () => {
    const tokens = read('../app/ui-tokens.css');
    for (const chip of ['phase', 'kite']) {
      const key = `${chip}Short`;
      expect(LAYOUT.header.chipCh[key], key).toBeGreaterThan(0);
      expect(tokens).toContain(`--chip-${key}-w: ${LAYOUT.header.chipCh[key]}ch;`);
      expect(css).toContain(`.chip[data-chip='${chip}'] { min-width: var(--chip-${chip}-w); --short-w: var(--chip-${key}-w); }`);
    }
  });
});

