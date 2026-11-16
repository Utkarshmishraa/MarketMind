// Owner 16 Nov 2026 ("No two UI pages should look completely different; layout and components must be reused so repeat
// fix work is avoided"): the ONE design rules, as guards.
//  1. Tokens only: outside components/ui no component defines its own colours (hex / rgb / hsl), px font sizes, raw px
//     spacing or grid column rules in CSS, inline style objects, its own <table> markup or its own chip / tag / pill / tile / dialog
//     component. The shared pieces are components/ui (Card via CardGrid, Section, DataTable, Chip / StatusChip /
//     ProvenanceChip, StatTile / FactTiles, KeyValueRows / FactRows / GlanceRows, Drawer, EmptyState, Loading,
//     ErrorState / StateLine) on the tokens of core/config/ui (scripts/ui_tokens.py).
//     Existing debt is listed per file in core/config/ui/one-design.json `debt`: a count may only go DOWN (a page builder
//     lowers its file's numbers and the entry with them); a file not listed must have none. `allow` is the short reasoned
//     list of files that draw charts or the Option chain's full- and half-width content (their own geometry).
//     Refresh after lowering debt: UPDATE_ONE_DESIGN=1 on this file rewrites `debt` (never to raise a number by hand).
//  2. One page frame: every route's page component renders through components/ui PageLayout (KPI strip, state line,
//     card grid in act-now / watch / info order, drawer), except the reasoned `frameExempt` routes.
// Fails on the old code: core/config/ui/one-design.json and lib/ui-core/page-frame.js did not exist.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {rankCards, frameState} from '../lib/ui-core/page-frame.js';
import {innerScrollCount} from '../lib/ui-core/inner-scroll.js';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const CONFIG = path.resolve(WEB, '../config/ui/one-design.json');
const RULES = JSON.parse(fs.readFileSync(CONFIG, 'utf8'));

export const KINDS = Object.freeze({
  colour: {ext: /\.css$/, rx: /#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(/g},
  fontPx: {ext: /\.css$/, rx: /font-size:\s*[\d.]+px/g},
  gridRule: {ext: /\.css$/, rx: /grid-template-columns\s*:/g},
  // owner 16 Nov 2026: spacing from the one scale (--sp1 .. --sp6, --gap, --pad), never a raw px padding, margin or gap
  spacePx: {ext: /\.css$/, rx: /(?:padding|margin|gap)[a-z-]*\s*:[^;}]*?\b\d+px/g},
  inlineStyle: {ext: /\.(jsx|tsx)$/, rx: /style=\{\{/g},
  table: {ext: /\.(jsx|tsx)$/, rx: /<table\b/g},
  ownPiece: {ext: /\.(jsx|tsx)$/, rx: /^(?:export )?(?:function|const) (?:Chip|Tag|Badge|Pill|\w*Tiles?|\w*Dialog|\w*Modal)\b/gm},
  // owner 16 Nov 2026 (Option chain item 9: "has a scroll bar too"): a box with a fixed height that scrolls inside itself.
  // Counted in every stylesheet, the allowlisted ones too; the Option chain's chain matrix ([data-chain-scroll]) is the
  // one allowed inner scroll (its mirrored layout).
  innerScroll: {ext: /\.css$/, count: innerScrollCount, evenAllowed: true},
  // owner 16 Nov 2026 (item 10: "the CSS, font family and icons on all screens are different"): one font stack for text and
  // one for numbers, read from the tokens (--font-sans / --font-mono; the page's --sans / --mono aliases); a raw px size in
  // a font shorthand or an inline fontSize is off the type scale; an emoji or symbol used as an icon in code outside
  // components/ui (the shared Icon is the one icon set)
  fontFamily: {ext: /\.(css|jsx|tsx|js|ts)$/, count: fontFamilyCount},
  offScaleFont: {ext: /\.(css|jsx|tsx)$/, rx: /\bfont:\s*(?:\d{3}\s+)?[\d.]+px|fontSize:\s*['"]?\d/g},
  nonSharedIcon: {ext: /\.(jsx|tsx|js|ts)$/, count: iconCharCount},
});

/** font-family declarations that do not read the tokens (CSS) and fontFamily in code (JSX / JS). */
export function fontFamilyCount(src) {
  const css = (String(src).match(/font-family\s*:[^;}]*/g) || []).filter((d) => !/var\(--(?:font-sans|font-mono|sans|mono)\)|inherit/.test(d));
  const js = (String(src).match(/fontFamily\s*:\s*['"`][^'"`]+['"`]/g) || []).filter((d) => !/var\(--font-(?:sans|mono)\)/.test(d));
  return css.length + js.length;
}

const ICON_CHARS = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B50}\u{23F0}-\u{23FA}\u{231A}\u{231B}]/gu;
/** Emoji and pictographic symbols in code (comments left out). */
export function iconCharCount(src) {
  const code = String(src).replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');
  return (code.match(ICON_CHARS) || []).length;
}

function files(dir) {
  return fs.readdirSync(dir, {withFileTypes: true}).flatMap((e) => {
    const p = path.join(dir, e.name);
    return e.isDirectory() ? files(p) : [p];
  });
}

/** {file: {kind: count}} over components/ (components/ui and the allowlist left out). */
export function measure() {
  const out = {};
  for (const abs of files(path.join(WEB, 'components'))) {
    const rel = path.relative(WEB, abs).split(path.sep).join('/');
    if (rel.startsWith('components/ui/')) continue;
    const src = fs.readFileSync(abs, 'utf8');
    for (const [kind, {ext, rx, count, evenAllowed}] of Object.entries(KINDS)) {
      if (!ext.test(rel) || (RULES.allow[rel] && !evenAllowed)) continue;
      const n = count ? count(src) : (src.match(rx) || []).length;
      if (n) (out[rel] ||= {})[kind] = n;
    }
  }
  return out;
}

describe('one design: tokens and shared components only (owner 16 Nov 2026)', () => {
  it('every allowlisted file exists and says why', () => {
    for (const [file, why] of Object.entries(RULES.allow)) {
      expect(fs.existsSync(path.join(WEB, file)), file).toBe(true);
      expect(String(why).length, file).toBeGreaterThan(20);
    }
  });

  it('no component outside components/ui adds its own colours, sizes, grid rules, inline styles, tables or chips', () => {
    const now = measure();
    if (process.env.UPDATE_ONE_DESIGN === '1') {
      fs.writeFileSync(CONFIG, `${JSON.stringify({...RULES, debt: now}, null, 1)}\n`);
      return;
    }
    const grew = [];
    for (const [file, kinds] of Object.entries(now)) {
      for (const [kind, n] of Object.entries(kinds)) {
        const allowed = RULES.debt[file]?.[kind] ?? 0;
        if (n > allowed) grew.push(`${file}: ${kind} ${n} (allowed ${allowed}; use components/ui and the tokens)`);
      }
    }
    expect(grew).toEqual([]);
  });

  it('the debt list only holds what is still there (lower it as you fix)', () => {
    const now = measure();
    const stale = [];
    for (const [file, kinds] of Object.entries(RULES.debt)) {
      for (const [kind, n] of Object.entries(kinds)) if ((now[file]?.[kind] ?? 0) < n) stale.push(`${file}: ${kind} now ${now[file]?.[kind] ?? 0}, listed ${n}`);
    }
    expect(stale).toEqual([]);
  });
});

/** The local modules a component file imports (relative and @/components), for following a page to its frame. */
function importsOf(abs) {
  const src = fs.readFileSync(abs, 'utf8');
  return [...src.matchAll(/(?:from |import\()['"](\.{1,2}\/[^'"]+|@\/components\/[^'"]+)['"]/g)].map((m) => {
    const base = m[1].startsWith('@/') ? path.join(WEB, m[1].slice(2)) : path.resolve(path.dirname(abs), m[1]);
    return ['', '.jsx', '.tsx', '.js', '.ts', '/index.ts', '/index.js'].map((x) => base + x).find((p) => fs.existsSync(p) && fs.statSync(p).isFile());
  }).filter(Boolean);
}
function reachesFrame(abs, depth = 3, seen = new Set()) {
  if (seen.has(abs)) return false;
  seen.add(abs);
  const src = fs.readFileSync(abs, 'utf8');
  if (/<PageLayout\b/.test(src)) return true;
  return depth > 0 && importsOf(abs).some((f) => !f.includes(`${path.sep}ui${path.sep}`) && reachesFrame(f, depth - 1, seen));
}

describe('one page frame (owner 16 Nov 2026)', () => {
  const routes = fs.readdirSync(path.join(WEB, 'app'), {withFileTypes: true}).filter((e) => e.isDirectory() && e.name !== 'api')
    .map((e) => ({route: `/${e.name}`, page: ['page.jsx', 'page.tsx', 'page.js'].map((f) => path.join(WEB, 'app', e.name, f)).find((f) => fs.existsSync(f))}))
    .filter((r) => r.page);

  it('every route renders through components/ui PageLayout, or is a reasoned exemption', () => {
    const missing = routes.filter((r) => !RULES.frameExempt[r.route] && !reachesFrame(r.page)).map((r) => r.route);
    expect(missing).toEqual([]);
    for (const [route, why] of Object.entries(RULES.frameExempt)) {
      expect(routes.some((r) => r.route === route), route).toBe(true);
      expect(String(why).length, route).toBeGreaterThan(20);
    }
  });

  it('the frame orders cards act now, watch, info; lead cards first; calm and empty cards rank info', () => {
    const cards = [{id: 'i', urgency: 'info'}, {id: 'w', urgency: 'watch'}, {id: 'a', urgency: 'act'}, {id: 'quiet', urgency: 'act', calm: true},
      {id: 'mine', urgency: 'info', lead: true}, {id: 'none', urgency: 'act', empty: true}, {id: 'a2', urgency: 'act'}];
    expect(rankCards(cards).map((c) => c.id)).toEqual(['mine', 'a', 'a2', 'w', 'i', 'quiet', 'none']);
  });

  it('the frame has one state line: loading, error, empty and closed in words', () => {
    expect(frameState({state: 'loading'})).toMatchObject({kind: 'loading', text: 'Reading this page…'});
    expect(frameState({state: 'error', reason: 'the ideas service did not answer'}).text).toBe('This page could not be read: the ideas service did not answer');
    expect(frameState({state: 'closed', session: {mode: 'CLOSED'}}).kind).toBe('closed');
    expect(frameState({state: 'closed', session: {mode: 'LIVE'}})).toBeNull();
    expect(frameState({})).toBeNull();
  });
});
