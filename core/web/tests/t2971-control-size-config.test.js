import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

// T-2971 (owner 5 Nov: "the buttons on the screens are bloated ... nothing should be bloated on any resolution"). Root
// cause: there was no one control size. The comfort density rule (app/globals.css) gave every page-module button, select
// and text box a 36 px floor with a mouse, and the modules kept their own copies (32, 36, 38 px; 44 px in phone-WIDTH
// blocks, so a narrow mouse window got touch sizes too). Now the size is ONE config, lib/ui-core/ui.css --ctl-* (the
// least height --ctl-h and the bounds e2e t2971-control-size reads from the page); the touch floor stays the one
// coarse-pointer rule (T-1951). Fails on the old CSS: the 36 px comfort floor and the module copies.
const ROOT = join(__dirname, '..');
const read = (...p) => readFileSync(join(ROOT, ...p), 'utf8');
const UI_CSS = join(ROOT, 'lib', 'ui-core', 'ui.css');

function cssFiles(dir) {
  return readdirSync(dir).flatMap((name) => {
    if (name === 'node_modules' || name.startsWith('.')) return [];
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return cssFiles(path);
    return name.endsWith('.css') ? [path] : [];
  });
}
/** [selector, declarations] of every plain rule (comments dropped; at-rule heads are not selectors). */
function rules(css) {
  const out = [];
  const text = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const rx = /([^{}]+)\{([^{}]*)\}/g;
  for (let m = rx.exec(text); m; m = rx.exec(text)) out.push([m[1].trim(), m[2]]);
  return out;
}
// a small control: a button, a field, a disclosure line or a module's button-like class
const CONTROL = /(^|[\s,>+~(])(button|select|input|textarea|summary)\b|\.(btn|seg|tab|tabs|toggle|pick|why|copy|chip|pill|search|select|link|more)[A-Za-z]*\b/i;

describe('T-2971 one control size config', () => {
  it('ui.css holds the control size tokens: the least height and the bounds of every kind', () => {
    const css = read('lib', 'ui-core', 'ui.css');
    for (const token of ['--ctl-h', '--ctl-h-max', '--ctl-chip-h-max', '--ctl-tab-h-max', '--ctl-field-h-max', '--ctl-font-max',
      '--ctl-pad-x-max', '--ctl-pad-y-max', '--ctl-fit-slack']) expect(css, token).toMatch(new RegExp(`${token}: \\d+px;`));
    // the least height is inside its bound, and the mouse value never takes the touch floor (that is --tap-min's job)
    const px = (t) => Number(css.match(new RegExp(`${t}: (\\d+)px;`))[1]);
    expect(px('--ctl-h')).toBeLessThanOrEqual(px('--ctl-h-max'));
    expect(px('--ctl-h')).toBeLessThan(44);
  });

  it('the comfort density rule gives page controls the one height, not 36 px', () => {
    const globals = read('app', 'globals.css');
    const comfort = rules(globals).filter(([sel]) => sel.includes("data-density='comfort'"));
    expect(comfort.length).toBeGreaterThan(0);
    const floors = comfort.filter(([, body]) => /min-height\s*:/.test(body)).map(([sel, body]) => `${sel.slice(-60)} { ${body.trim()} }`);
    expect(floors.filter((r) => !/min-height:\s*var\(--ctl-h\)/.test(r)), 'comfort floors not on --ctl-h').toEqual([]);
  });

  it('no stylesheet keeps its own px height for a small control (they read --ctl-h)', () => {
    const copies = [];
    for (const path of [...cssFiles(join(ROOT, 'app')), ...cssFiles(join(ROOT, 'components')), ...cssFiles(join(ROOT, 'lib'))]) {
      if (path === UI_CSS) continue;
      for (const [sel, body] of rules(readFileSync(path, 'utf8'))) {
        const h = body.match(/(?:^|;)\s*min-height\s*:\s*(\d+(?:\.\d+)?)px/);
        if (h && Number(h[1]) >= 24 && CONTROL.test(sel)) copies.push(`${relative(ROOT, path).replace(/\\/g, '/')}: ${sel.replace(/\s+/g, ' ').slice(0, 80)} min-height ${h[1]}px`);
      }
    }
    expect(copies).toEqual([]);
  });

  it('the rule reader sees the old forms', () => {
    const old = ".viewport-layout :is(button, select):not([class*='ui-']) { min-height: 36px; }\n.btn { padding: 5px 11px; min-height: 32px; }\n@media (max-width: 599px) {\n  .chip, .seg button { min-height: 44px; }\n}";
    const hits = rules(old).filter(([sel, body]) => /min-height\s*:\s*\d+px/.test(body) && CONTROL.test(sel)).map(([sel]) => sel);
    expect(hits).toEqual([".viewport-layout :is(button, select):not([class*='ui-'])", '.btn', '.chip, .seg button']);
  });
});
