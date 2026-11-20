import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';
import { LAYOUT } from '../lib/ui-layout.js';

// T-1951 (live FAIL 26 Oct, tester phone 384 px): the touch floor lived in per-module `@media (pointer: coarse)` copies,
// and each copy lost to a stronger selector (comfort density 36 px) or was missing (header page tabs). The floor is now ONE
// rule in lib/ui-core/ui.css on the --touch-target token; a module that adds its own coarse-pointer size is a second
// owner of the same job and can lose the cascade again. Fails on the old CSS (eight module copies, no token).
const ROOT = join(__dirname, '..');
const UI_CSS = join(ROOT, 'lib', 'ui-core', 'ui.css');

function cssFiles(dir) {
  return readdirSync(dir).flatMap((name) => {
    if (name === 'node_modules' || name.startsWith('.')) return [];
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return cssFiles(path);
    return name.endsWith('.css') ? [path] : [];
  });
}

describe('T-1951 one touch-target floor', () => {
  it('the token is 44 px (WCAG 2.5.5) and the one rule reads it on a coarse pointer, winning over module sizes', () => {
    expect(LAYOUT.touchTarget).toBeGreaterThanOrEqual(44);
    expect(readFileSync(join(ROOT, 'app', 'ui-tokens.css'), 'utf8')).toContain(`--touch-target: ${LAYOUT.touchTarget}px;`);
    const css = readFileSync(UI_CSS, 'utf8');
    const block = css.slice(css.indexOf('@media (pointer: coarse)'));
    expect(css).toMatch(/:root \{ --tap-min: 0px; \}/);   // a mouse layout keeps its sizes
    expect(block).toMatch(/^@media \(pointer: coarse\) \{\s*:root \{ --tap-min: var\(--touch-target\); \}\s*:where\(/);
    expect(block).toMatch(/min-height: var\(--tap-min\) !important; min-width: var\(--tap-min\) !important;/);
    for (const control of ["a[href]", 'button', 'summary', 'select', "[role='tab']", "[role='button']"]) {
      expect(block.slice(block.indexOf(':where('), block.indexOf(') {', block.indexOf(':where('))), control).toContain(control);
    }
  });

  // T-2834 (nightly 4 Nov): the copies came back as `min-height: var(--touch-target, 44px)` inside a module's own
  // coarse-pointer block (Shell chips, News check box), which the old 44px-literal match no longer saw. Any min size
  // inside a module's `@media (pointer: coarse)` block is a second owner; a module uses var(--tap-min) instead.
  const coarseBlocks = (css) => {
    const out = [];
    const rx = /@media[^{]*pointer:\s*coarse[^{]*\{/g;
    for (let m = rx.exec(css); m; m = rx.exec(css)) {
      let depth = 1, i = m.index + m[0].length;
      for (; i < css.length && depth; i += 1) depth += css[i] === '{' ? 1 : css[i] === '}' ? -1 : 0;
      out.push(css.slice(m.index, i));
    }
    return out;
  };
  it('the block reader sees a nested copy with the token fallback (the 4 Nov form)', () => {
    const old = '@media (max-width: 599px) {\n  @media (pointer: coarse) {\n    .check { min-height: var(--touch-target, 44px); }\n  }\n}';
    expect(coarseBlocks(old).some(b => /min-(?:height|width)\s*:/.test(b))).toBe(true);
    expect(coarseBlocks('@media (pointer: coarse) { .a { display: inline-flex; } }').some(b => /min-(?:height|width)\s*:/.test(b))).toBe(false);
  });

  it('T-4298: the header index links are flex boxes on the touch floor, so they are not 15 px tall on a phone (an inline link ignores min-height)', () => {
    const rule = /\.mktLink \{([^}]*)\}/.exec(readFileSync(join(ROOT, 'components', 'shell', 'Shell.module.css'), 'utf8'))[1];
    expect(rule).toMatch(/display: inline-flex/);
    expect(rule).toMatch(/min-height: var\(--tap-min\)/);   // 0 with a mouse, 44 px on a touch screen
  });

  it('no other stylesheet keeps its own coarse-pointer size', () => {
    const copies = [...cssFiles(join(ROOT, 'app')), ...cssFiles(join(ROOT, 'components')), ...cssFiles(join(ROOT, 'lib'))]
      .filter((path) => path !== UI_CSS && coarseBlocks(readFileSync(path, 'utf8')).some(b => /min-(?:height|width)\s*:/.test(b)))
      .map((path) => relative(ROOT, path).replace(/\\/g, '/'))
    expect(copies).toEqual([]);
  });
});
