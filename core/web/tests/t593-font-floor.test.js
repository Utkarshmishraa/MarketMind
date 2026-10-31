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

  it('keeps every Development font size at or above 12 px (T-1612 redesign: tags, ages and ticket links are 12 px)', () => {
    expect(development).not.toMatch(/font-size:\s*(?:1[01]|[0-9])(?:\.\d+)?px/);
    expect(development).toMatch(/\.tag\s*\{[^}]*font-size:\s*12px/);
  });
});
