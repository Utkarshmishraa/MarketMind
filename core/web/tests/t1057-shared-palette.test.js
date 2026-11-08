import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const files = [
  'system/AccountsView.jsx',   // T-1198: the Accounts part of the retired legacy Settings page
  'portfolio/PortfolioPage.jsx',
  'trades/Trades.module.css',   // owner 8 Nov 2026: the rebuilt Trades page, shared tokens only
  'personal/CopyKiteSymbol.module.css',
  'settings/Settings.module.css',   // R11-34
];

describe('T-1057 legacy screens use the shared palette', () => {
  for (const file of files) {
    it(`${file} has no literal colours or hex opacity suffixes`, () => {
      const source = fs.readFileSync(fileURLToPath(new URL(`../components/${file}`, import.meta.url)), 'utf8');
      expect(source.match(/#[\da-f]{3,8}\b|\brgba?\s*\(/gi)).toBeNull();
      expect(source.match(/\$\{[^}]+\}[\da-f]{2}(?=[` ,])/gi)).toBeNull();
      expect(source).toContain('var(--');
    });
  }
});
