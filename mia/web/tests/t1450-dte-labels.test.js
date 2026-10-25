// T-1450 (left from T-878 / T-876): days to expiry read in words with the day kind named (old Desk card line:
// 'DTE 3 (calendar) · 2 trading', 'DTE UNAVAILABLE (...)'), and the two time-of-day volume ratios are marked
// UNCALIBRATED in the settings register (no past-data calibration on the T-876 baseline; values unchanged).
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
import path from 'node:path';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const timeLine = tf => M.cardFactLines({time_facts: tf}).find(l => /Time/.test(JSON.stringify(l)));
const text = l => JSON.stringify(l);

describe('T-1450 days to expiry in words', () => {
  it('names calendar and trading days, never the bare DTE code', () => {
    const l = text(timeLine({dte_calendar: 3, dte_trading: 2, fo_close_at: '15:30'}));
    expect(l).toContain('3 calendar days to expiry (2 trading days)');
    expect(l).not.toMatch(/\bDTE\b/);
    expect(text(timeLine({dte_calendar: 1, dte_trading: 1}))).toContain('1 calendar day to expiry (1 trading day)');
  });

  it('a missing expiry says why in words', () => {
    const l = text(timeLine({unavailable: {expiry: 'no expiry on the contract'}}));
    expect(l).toContain('days to expiry not available (no expiry on the contract)');
    expect(l).not.toMatch(/\bDTE\b|UNAVAILABLE \(no expiry/);
  });
});

describe('T-1450 volume ratios are marked UNCALIBRATED (values unchanged)', () => {
  const reg = readFileSync(path.resolve(__dirname, '../../config/settings_registry.yaml'), 'utf8');
  const ideas = readFileSync(path.resolve(__dirname, '../../config/ideas.yaml'), 'utf8');
  it.each(['min_bar_volume_ratio', 'at_volume_ratio'])('%s', key => {
    expect(reg).toMatch(new RegExp(`T-1450: the volume ratio ${key} \\(3\\.0, [^']*UNCALIBRATED`));
    expect(ideas).toMatch(new RegExp(`${key}: 3\\.0`));
  });
});
