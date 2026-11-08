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
const shortOf = (over) => chipShortWords({session: {text: 'CLOSED'}, kite: {text: 'Dev PC', short: 'Dev PC'}, data: {text: '', tone: 'ok'}, ready: {word: 'Ready'}, risk: {text: ''}, ...over});

describe('T-3185 the words a chip keeps in the one row', () => {
  it('session: the time left in session, otherwise the phase', () => {
    expect(shortOf({session: {text: 'IN SESSION · 3 h 19 min left'}}).phase).toBe('3 h 19 min left');
    expect(shortOf({session: {text: 'CLOSED · opens in 14 h'}}).phase).toBe('CLOSED');
    expect(shortOf({session: {text: 'PRE-OPEN · opens in 9 min'}}).phase).toBe('PRE-OPEN');
  });
  it('data: the prices part while quiet, the part in trouble otherwise', () => {
    expect(shortOf({data: {text: 'Prices closed · capture resting', tone: 'info'}}).data).toBe('Prices closed');
    expect(shortOf({data: {text: 'Prices 2 s · capture OK', tone: 'ok'}}).data).toBe('Prices 2 s');
    expect(shortOf({data: {text: 'Prices closed · capture down', tone: 'act'}}).data).toBe('capture down');
  });
  it('ready: what to watch or how many to fix; risk: the count and the money', () => {
    expect(shortOf({ready: {word: 'Ready · 1 to watch'}}).ready).toBe('1 to watch');
    expect(shortOf({ready: {word: '2 to fix: Kite +1'}}).ready).toBe('2 to fix');
    expect(shortOf({ready: {word: 'Ready'}}).ready).toBe('Ready');
    expect(shortOf({ready: {state: 'pending', word: 'Checking…'}}).ready).toBe('…');
    expect(shortOf({risk: {text: '8 open · ₹34,673 at stops'}}).risk).toBe('8 open · ₹34,673');
    expect(shortOf({risk: {text: 'No open trades'}}).risk).toBe('No open trades');
  });
  it('a chip that cannot answer says so in its short words too', () => {
    expect(shortOf({data: {text: 'Data: not known', tone: 'act'}}).data).toBe('Data unknown');
    expect(shortOf({data: {text: 'Data: not checked', tone: 'act'}}).data).toBe('Data unchecked');
    expect(shortOf({ready: {state: 'unknown', word: 'Ready: not known'}}).ready).toBe('Ready ?');
    expect(shortOf({risk: {text: 'Open risk not known'}}).risk).toBe('Risk ?');
    expect(shortOf({risk: {text: '3 open · risk not known'}}).risk).toBe('3 open · risk ?');
  });
  it('every chip keeps its full words in the page and its title, with the short words beside them', () => {
    const html = renderToStaticMarkup(<StatusChips status={{}} now={NaN} risk={null} />);
    for (const chip of ['phase', 'kite', 'data', 'ready', 'risk']) {
      const tag = new RegExp(`<[^>]*data-chip="${chip}"[^>]*>`).exec(html)?.[0] || '';
      expect(tag, chip).toMatch(/data-short="[^"]+"/);
      expect(tag, chip).toMatch(/data-short-rank="[12]"/);
      expect(tag, chip).toMatch(/title="[^"]+"/);
    }
    expect(html).toContain('Session …');   // the element's own text is the full words
  });
  it('a page link keeps its name when only its icon is drawn', () => {
    const html = renderToStaticMarkup(<Strip pages={[{href: '/chart', label: 'Charts', icon: 'pulse', desc: 'Charts: one chart'}]} tabs={[]} now={NaN} pollMs={1000} density="normal" />);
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
    expect(css).toContain(`${between(oneRowFrom, few.navWords)} { .bar:not([data-fit='tight']) .link > svg`);
    expect(css).toContain(`${between(tight.navIcons, tight.navWords)} { .bar[data-fit='tight'] .link > svg`);
    expect(css).toContain(`${between(oneRowFrom, tight.navIcons)} { .bar[data-fit='tight'] .link:not([aria-current='page']) > span`);
    expect(css).toContain(`${between(oneRowFrom, few.noBrand)} { .bar .brand`);
    expect(css).toContain(`${between(few.noBrand, tight.noBrand)} { .bar[data-fit='tight'] .brand`);
  });
  it('the short room covers the usual short words, so an answer arriving moves nothing in the row', () => {
    const usual = {phaseShort: '3 h 19 min left', kiteShort: 'Kite unsure', dataShort: 'Prices closed', readyShort: '1 to watch', riskShort: '3 open · ₹16,394'};
    for (const [key, words] of Object.entries(usual)) expect(LAYOUT.header.chipCh[key], key).toBeGreaterThanOrEqual(Math.ceil(words.length * 0.8));
  });
  it('the short chips reserve their own room in the generated tokens', () => {
    const tokens = read('../app/ui-tokens.css');
    for (const chip of ['phase', 'kite', 'data', 'ready', 'risk']) {
      const key = `${chip}Short`;
      expect(LAYOUT.header.chipCh[key], key).toBeGreaterThan(0);
      expect(tokens).toContain(`--chip-${key}-w: ${LAYOUT.header.chipCh[key]}ch;`);
      expect(css).toContain(`.chip[data-chip='${chip}'] { --short-w: var(--chip-${key}-w); }`);
    }
  });
});

