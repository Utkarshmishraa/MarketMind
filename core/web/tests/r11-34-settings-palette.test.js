// R11-34 (T-2729): the Kite connection card's CSS keeps no palette of its own: the shared tokens carry light and dark,
// and its primary button is the app's accent.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const read = rel => fs.readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');
const css = read('../components/settings/Settings.module.css').replace(/\/\*[\s\S]*?\*\//g, '');
const shared = [...new Set([...read('../app/ui-tokens.css').matchAll(/^\s*(--[A-Za-z0-9-]+):/gm)].map(m => m[1]))];

describe('R11-34 Settings CSS follows the shared tokens', () => {
  it('has no literal colour and no light-theme palette block', () => {
    expect(css.match(/#[\da-f]{3,8}\b|\brgba?\s*\(/gi)).toBeNull();
    expect(css).not.toMatch(/data-theme/);
  });
  it('never redefines a shared token, and the primary button is the accent', () => {
    expect(shared.filter(name => new RegExp(`(^|[;{\\s])${name}\\s*:`).test(css))).toEqual([]);
    expect(css).toMatch(/--pri:\s*var\(--accent\)/);
    expect(css).toMatch(/--onpri:\s*var\(--accent-ink\)/);
  });
});
