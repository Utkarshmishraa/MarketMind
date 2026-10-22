import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const portfolio = fs.readFileSync(path.join(__dirname, '..', 'components', 'portfolio', 'PortfolioPage.jsx'), 'utf8');
const development = fs.readFileSync(path.join(__dirname, '..', 'components', 'DevelopmentBoard.module.css'), 'utf8');

describe('T-593 targeted 12 px font floor regressions', () => {
  it('keeps every Portfolio inline font size at or above 12 px (T-595 reworked the empty state)', () => {
    expect(portfolio).not.toMatch(/fontSize:\s*(?:1[01]|[0-9])(?![0-9.])/);
    expect(portfolio).not.toMatch(/font-size:\s*(?:1[01]|[0-9])(?:\.\d+)?px/);
  });

  it('keeps Development ticket owner labels at or above 12 px instead of browser small text', () => {
    expect(development).toMatch(/\.ticket small(?:,[^{]*)?\{[^}]*font-size:\s*12px/);   // T-1102 groups it with the meta lines
  });
});
