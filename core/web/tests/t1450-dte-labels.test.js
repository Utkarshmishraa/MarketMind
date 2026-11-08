// T-1450 (left from T-876): the two time-of-day volume ratios are marked UNCALIBRATED in the settings register (no
// past-data calibration on the T-876 baseline; values unchanged). T-3266: the days-to-expiry card line went with the old
// Desk's card facts.
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import path from 'node:path';

describe('T-1450 volume ratios are marked UNCALIBRATED (values unchanged)', () => {
  const reg = readFileSync(path.resolve(__dirname, '../../config/settings_registry.yaml'), 'utf8');
  const ideas = readFileSync(path.resolve(__dirname, '../../config/ideas.yaml'), 'utf8');
  it.each(['min_bar_volume_ratio', 'at_volume_ratio'])('%s', key => {
    expect(reg).toMatch(new RegExp(`T-1450: the volume ratio ${key} \\(3\\.0, [^']*UNCALIBRATED`));
    expect(ideas).toMatch(new RegExp(`${key}: 3\\.0`));
  });
});
