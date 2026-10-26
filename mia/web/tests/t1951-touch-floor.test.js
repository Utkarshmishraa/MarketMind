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

  it('no other stylesheet keeps its own coarse-pointer size', () => {
    // Exception for the lead to retire (T-1951 hand-back 26 Oct): the Desk's own copy landed in parallel from the Desk
    // owner's round; it is folded into the one rule (keeping its .listgrip exemption) by whoever owns Desk.module.css next.
    const PENDING = new Set(['components/desk/Desk.module.css']);
    const copies = [...cssFiles(join(ROOT, 'app')), ...cssFiles(join(ROOT, 'components')), ...cssFiles(join(ROOT, 'lib'))]
      .filter((path) => path !== UI_CSS && /pointer:\s*coarse/.test(readFileSync(path, 'utf8')))
      .map((path) => relative(ROOT, path).replace(/\\/g, '/'))
      .filter((path) => !PENDING.has(path));
    expect(copies).toEqual([]);
  });
});
