import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const CTX = require('../lib/desk-logic/context-panel.js');

describe('Desk market-context age by confirmed session phase (T-1474)', () => {
  const stale = {stale: true, stale_reason: '7 h', as_of: new Date('2026-10-23T05:00:00Z')};

  it('keeps a stale warning during the market session', () => {
    expect(CTX.staleText(stale, false)).toBe('STALE · 7 h');
  });

  it('labels the last read as history after the shell confirms the market is closed', () => {
    expect(CTX.staleText(stale, true)).toBe('as of 10:30');
  });
});
