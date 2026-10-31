// T-2205 (owner 29 Oct 09:50, Chrome desktop: "on charts page when opening two charts it gets squeezed and doesn't use
// the full height available in the viewport"). Root cause: one fixed 560 px chart frame (--chartH) shared by both panes
// at every window height. Behaviour checked on the stylesheet rules and the one layout config (never pixels): outside
// the phone window size class the chart grid is a size container, the frame fills it (100cqh less the readout row), a
// pair splits that height underlying / contract by the config ratio, each pane and a single chart have config floors.
// Fails on the old CSS: no fill rule, no split, the frame kept var(--chartH) = 560px.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { LAYOUT } from '../lib/ui-layout.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = rel => readFileSync(path.resolve(here, rel), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
const chartCss = read('../components/chart/LiveChart.module.css');
const tokensCss = read('../app/ui-tokens.css');

/** [{media, selector, body}] of every rule, with the enclosing @media query ('' at top level). */
function rulesOf(sheet) {
  const out = [];
  let media = '', depth = 0, buf = '', sel = '';
  for (const ch of sheet) {
    if (ch === '{') {
      const head = buf.trim(); buf = '';
      if (head.startsWith('@media')) { media = head.slice(6).trim(); depth = 1; } else sel = head;
    } else if (ch === '}') {
      if (sel) { out.push({ media: depth ? media : '', selector: sel, body: buf.trim() }); sel = ''; buf = ''; }
      else { media = ''; depth = 0; buf = ''; }
    } else buf += ch;
  }
  return out;
}
const RULES = rulesOf(chartCss);
const decl = (body, prop) => body.split(';').map(d => d.trim()).find(d => d.startsWith(`${prop}:`))?.slice(prop.length + 1).trim();
const token = name => tokensCss.match(new RegExp(`--${name}:\\s*([^;]+);`))?.[1].trim();

/** The window sizes a media query matches, evaluated for the plain width / height / orientation features it uses. */
function matches(media, { w, h }) {
  if (!media) return true;
  return media.split(',').some(alt => [...alt.matchAll(/\(([\w-]+):\s*([\w.]+)\)/g)].every(([, f, v]) => {
    const n = parseFloat(v);
    if (f === 'min-width') return w >= n;
    if (f === 'max-width') return w <= n;
    if (f === 'min-height') return h >= n;
    if (f === 'max-height') return h <= n;
    if (f === 'orientation') return v === (w > h ? 'landscape' : 'portrait');
    throw new Error(`unexpected media feature ${f}`);
  }));
}
/** The last body for a selector in force at a window size (source order; equal selectors only). */
const inForce = (selector, size) => RULES.filter(r => r.selector === selector && matches(r.media, size)).map(r => r.body);
const prop = (selector, name, size) => inForce(selector, size).map(b => decl(b, name)).filter(Boolean).at(-1);

const phone = LAYOUT.bp.phone;
const DESKTOP = { w: 1512, h: 795 }, TALL = { w: 1920, h: 1080 }, MEDIUM = { w: 820, h: 1180 };
const PHONE = { w: LAYOUT.viewports.phone.w, h: LAYOUT.viewports.phone.h };
const PHONE_SIDEWAYS = { w: phone.landscapeMaxWidth - 223, h: phone.landscapeMaxHeight - 116 };   // 800 x 384

describe('T-2205 the Charts chart area fills the page height (layout.json chartFill)', () => {
  it('the fill values live in the one layout config and reach the generated tokens', () => {
    const f = LAYOUT.chartFill;
    expect(f.split.underlying + f.split.contract).toBe(100);
    expect(f.split.underlying).toBeGreaterThan(f.split.contract);   // the underlying on top gets the larger share
    expect(token('chart-split-underlying')).toBe(String(f.split.underlying));
    expect(token('chart-split-contract')).toBe(String(f.split.contract));
    expect(token('chart-pane-min-h')).toBe(`${f.paneMinH}px`);
    expect(token('chart-single-min-h')).toBe(`${f.singleMinH}px`);
    expect(token('chart-below-h')).toBe(`${f.belowH}px`);
  });

  for (const [name, size] of [['desktop 1512x795', DESKTOP], ['desktop 1920x1080', TALL], ['medium 820x1180', MEDIUM]]) {
    it(`${name}: the chart grid is a size container that takes the page height, and the frame fills it`, () => {
      expect(prop('.grid', 'container-type', size)).toBe('size');
      expect(prop('.grid', 'flex', size)).toBe('1 1 0');
      // one chart: the container's height less the readout row, never under the single floor
      expect(prop('.frame', 'height', size)).toBe('max(var(--chart-single-min-h), calc(100cqh - var(--chart-below-h)))');
      // a pair: the same fill, never under two pane floors
      expect(prop('.frame.pairedFrame', 'height', size)).toMatch(/^max\(calc\(2 \* var\(--chart-pane-min-h\) \+ \d+px\), calc\(100cqh - var\(--chart-below-h\)\)\)$/);
      expect(prop('.pairedFrame', 'height', size)).toBeUndefined();   // the phone's auto height is not in force
      expect(prop('.root .frame.frame > *', 'height', size)).toBe('100%');   // PairedChart fills the frame
    });
    it(`${name}: two charts split the height underlying / contract from config, each with the config floor`, () => {
      const under = '.root .frame.pairedFrame > * > [data-pane=\'underlying\']';
      const contract = '.root .frame.pairedFrame > * > [data-pane=\'contract\']';
      expect(prop(under, 'flex', size)).toBe('var(--chart-split-underlying) 1 0');
      expect(prop(contract, 'flex', size)).toBe('var(--chart-split-contract) 1 0');
      for (const s of [under, contract]) expect(prop(s, 'min-height', size)).toBe('var(--chart-pane-min-h)');
      // the main chart's canvas gives way to the pane split (PairedChart's narrow 390 px canvas floor is not in force)
      expect(prop('.root .pairedFrame :global(.liveChartCanvas)', 'min-height', size)).toBe('0');
    });
  }

  for (const [name, size] of [['phone portrait', PHONE], ['phone held sideways', PHONE_SIDEWAYS]]) {
    it(`${name}: no fill rule (the phone class keeps its one full-width chart and fixed frame)`, () => {
      expect(prop('.grid', 'container-type', size)).toBeUndefined();
      expect(prop('.frame', 'height', size)).toBe('var(--chartH)');
      expect(prop('.pairedFrame', 'height', size)).toBe('auto');
    });
  }

  it('the fill media query is exactly "not the phone class" of layout.json bp.phone', () => {
    const fill = RULES.find(r => r.selector === '.grid' && /container-type/.test(r.body));
    const phoneRule = RULES.find(r => r.selector === '.pairedFrame' && decl(r.body, 'height') === 'auto');
    for (let w = 320; w <= 1400; w += 40) for (let h = 300; h <= 1100; h += 40) {
      const isPhone = w <= phone.maxWidth || (w <= phone.landscapeMaxWidth && h <= phone.landscapeMaxHeight && w > h);
      expect(matches(fill.media, { w, h })).toBe(!isPhone);
      expect(matches(phoneRule.media, { w, h })).toBe(isPhone);
    }
  });

  it('the old fixed 560 px desktop frame is gone and nothing scrolls inside the chart column', () => {
    expect(chartCss).not.toMatch(/--chartH:\s*560px/);
    for (const r of RULES.filter(x => /chart-|100cqh/.test(x.body))) expect(r.body).not.toMatch(/overflow(-y)?:\s*(auto|scroll)/);
  });
});
