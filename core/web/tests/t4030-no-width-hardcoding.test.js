// T-4030 (owner 17 Nov 2026 14:20: 'All pages ui must be dynamic so it can adjust to any screen size need not to hardcode at
// every width'): a static scan of every stylesheet of core/web (global, CSS modules and the generated token sheets) against
// the ONE layout rule, core/config/ui/layout.json.
//
// * A media query may name a width or height only from the layout config: the phone query (bp.phone), the shell
//   breakpoints (bp.*, header.fold) and the one-pixel steps either side of them. Any other number is a page-local screen
//   width (a "breakpoint special case").
// * A box must not be drawn at a fixed 200 px or more (width / height, not min- or max-).
// 21 Nov 2026: the media queries of classes no element carries any more (the old sidebar, signal-dashboard and insight-embed
// rules, the 900 / 1450 px .grid) were deleted. The offenders of 21 Nov 2026 are listed below as a LEDGER that can only shrink: a new offender fails the test, and a
// ledger entry that no longer exists fails too (delete it), so fixing one tightens the rule. The next step for each ledger
// row is to take its columns from the container (layout.json grid.colMinW / container queries) and delete the row.
import {readdirSync, readFileSync, statSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const LAYOUT = JSON.parse(readFileSync(path.resolve(WEB, '../config/ui/layout.json'), 'utf8'));

// media-query numbers (px) that are page-local today: file -> {value: how many queries use it}
const MEDIA_LEDGER = {
  'app/globals.css': {700: 2, 760: 4, 761: 1, 1100: 1},
  'components/chart/LiveChart.module.css': {760: 2, 1180: 1, 1181: 3, 1535: 1, 1536: 1},
  'components/shell/Shell.module.css': {1280: 3, 1339: 1, 1519: 1},
  'components/dashboard/Dashboard.module.css': {620: 1, 760: 1, 1181: 2},
  'components/ui/ui.module.css': {700: 3, 1100: 1},
  'components/chart/PairedChart.module.css': {900: 1},
  'components/market-insight/InsightScreen.module.css': {1181: 1},
  'components/market-insight/MarketInsight.module.css': {760: 1},
  'components/trades/history/Journal.module.css': {640: 1},
};
// fixed box sizes of 200 px or more: file -> the declarations
const FIXED_LEDGER = {
  'app/globals.css': ['width: 225px'],
  'components/chart/PairedChart.module.css': ['height: 460px'],
};
const FIXED_MIN_PX = 200;

function allowedWidths() {
  const out = new Set();
  const take = value => {
    if (typeof value === 'number') out.add(value);
    else if (value && typeof value === 'object') Object.entries(value).forEach(([k, v]) => { if (/^\d+$/.test(k)) out.add(Number(k)); take(v); });
  };
  take(LAYOUT.bp);
  take(LAYOUT.header.fold);
  const near = new Set();
  out.forEach(n => [n - 1, n, n + 1].forEach(x => near.add(x)));   // 'max-width: 599px' beside 'min-width: 600px'
  return near;
}

function stylesheets(dir = WEB, found = []) {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name === '.next' || name === 'tests') continue;
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) stylesheets(full, found);
    else if (name.endsWith('.css')) found.push(full);
  }
  return found;
}

const rel = file => path.relative(WEB, file).split(path.sep).join('/');
const strip = css => css.replace(/\/\*[\s\S]*?\*\//g, '');

function mediaNumbers(css) {
  const found = [];
  for (const m of strip(css).matchAll(/@media([^{]*)\{/g)) {
    for (const v of m[1].matchAll(/\((?:min|max)-(?:width|height)\s*:\s*(\d+)px\)/g)) found.push(Number(v[1]));
  }
  return found;
}

function fixedBoxes(css) {
  const found = [];
  for (const m of strip(css).matchAll(/(?<![-\w])(width|height)\s*:\s*(\d+)px/g)) if (Number(m[2]) >= FIXED_MIN_PX) found.push(`${m[1]}: ${m[2]}px`);
  return found;
}

describe('T-4030 no screen width is hard-coded outside the layout config', () => {
  const sheets = stylesheets();
  const allowed = allowedWidths();

  it('finds the stylesheets and the layout numbers it checks against', () => {
    expect(sheets.length).toBeGreaterThan(30);
    expect(allowed.has(LAYOUT.bp.phone.maxWidth) && allowed.has(LAYOUT.header.fold.oneRowFrom)).toBe(true);
  });

  it('a media query names only widths and heights of layout.json (the rest is the shrinking ledger)', () => {
    const actual = {};
    for (const file of sheets) {
      for (const n of mediaNumbers(readFileSync(file, 'utf8'))) {
        if (allowed.has(n)) continue;
        const at = (actual[rel(file)] ||= {});
        at[n] = (at[n] || 0) + 1;
      }
    }
    expect(actual).toEqual(MEDIA_LEDGER);
  });

  it('no box is drawn at a fixed 200 px or more outside the ledger', () => {
    const actual = {};
    for (const file of sheets) {
      const boxes = fixedBoxes(readFileSync(file, 'utf8'));
      if (boxes.length) actual[rel(file)] = boxes;
    }
    expect(actual).toEqual(FIXED_LEDGER);
  });

});
