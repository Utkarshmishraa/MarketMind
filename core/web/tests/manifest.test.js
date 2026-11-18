// T-480 (UD-6): a home-screen manifest named MarketMind, standalone, one SVG icon, and no service worker anywhere.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import manifest from '../app/manifest.js';

const root = path.join(__dirname, '..');

describe('web app manifest', () => {
  it('is MarketMind, standalone, with the SVG icon (T-803: plus the 192 / 512 PNGs Chrome needs to install it)', () => {
    const m = manifest();
    expect(m.name).toBe('MarketMind');
    expect(m.display).toBe('standalone');
    expect(m.icons).toContainEqual({ src: '/icon.svg', sizes: 'any', type: 'image/svg+xml' });
    expect(fs.existsSync(path.join(root, 'app', 'icon.svg'))).toBe(true);
  });
  it('registers no service worker', () => {
    const files = ['app', 'components', 'lib'].flatMap(d => fs.readdirSync(path.join(root, d), { recursive: true })
      .filter(f => /\.(jsx?|mjs|tsx?)$/.test(String(f))).map(f => path.join(root, d, String(f))));
    expect(files.filter(f => /serviceWorker\.register/.test(fs.readFileSync(f, 'utf8')))).toEqual([]);
  });
});
