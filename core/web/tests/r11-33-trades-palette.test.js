// R11-33 (T-2728): the Trades CSS keeps no palette of its own: the shared tokens (app/ui-tokens.css) carry light and
// dark, so the page has no light-theme copy and never redefines a shared token name.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const css = fs.readFileSync(fileURLToPath(new URL('../components/trades/Trades.module.css', import.meta.url)), 'utf8')
  .replace(/\/\*[\s\S]*?\*\//g, '');
const tokens = fs.readFileSync(fileURLToPath(new URL('../app/ui-tokens.css', import.meta.url)), 'utf8');
const shared = [...new Set([...tokens.matchAll(/^\s*(--[A-Za-z0-9-]+):/gm)].map(m => m[1]))];

describe('R11-33 Trades CSS follows the shared tokens', () => {
  it('has no literal colour and no light-theme palette block', () => {
    expect(css.match(/#[\da-f]{3,8}\b|\brgba?\s*\(/gi)).toBeNull();
    expect(css).not.toMatch(/data-theme/);
  });
  it('never redefines a shared token (a copy would stop following the theme)', () => {
    const redefined = shared.filter(name => new RegExp(`(^|[;{\\s])${name}\\s*:`).test(css));
    expect(redefined).toEqual([]);
    expect(css).toMatch(/var\(--panel\)/);   // the shared tokens, read directly
  });
});
