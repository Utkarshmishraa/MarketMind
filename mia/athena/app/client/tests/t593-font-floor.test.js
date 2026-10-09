import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const portfolio = fs.readFileSync(path.join(__dirname, '..', 'components', 'portfolio', 'PortfolioPage.jsx'), 'utf8');
const development = fs.readFileSync(path.join(__dirname, '..', 'components', 'DevelopmentBoard.module.css'), 'utf8');

describe('T-593 targeted 12 px font floor regressions', () => {
  it('keeps the Portfolio supported-columns empty-state code at or above 12 px', () => {
    expect(portfolio).toMatch(/<code style=\{\{[^}]*fontSize:\s*12\s*\}\}>\s*CSV or Excel/);
  });

  it('keeps Development ticket owner labels at or above 12 px instead of browser small text', () => {
    expect(development).toMatch(/\.ticket small\s*\{[^}]*font-size:\s*12px/);
  });
});
