import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import path from 'node:path';

const require = createRequire(import.meta.url);
const contextPanel = require(path.resolve(__dirname, '../lib/desk-logic/context-panel.js'));

describe('T-1968 Market context footer', () => {
  it('uses readable source, shared IST expiry wording, and plain calibration words', () => {
    const text = contextPanel.metaText({
      source: 'KITE_LIVE',
      as_of: '2026-10-29T09:34:00+05:30',
      age_seconds: 32,
      expiry: '2026-10-27'
    });

    expect(text).toContain('Kite live');
    expect(text).toContain('exp Tue 27 Oct');
    expect(text).toContain('information only, not yet calibrated');
    expect(text).not.toMatch(/[A-Z]+_[A-Z]+/);
    expect(text).not.toMatch(/\b\d{4}-\d{2}-\d{2}\b/);
  });
});
