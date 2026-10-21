import { describe, expect, it } from 'vitest';

import { coverageDisplayStatus } from '../lib/decision-envelope.js';

describe('decision envelope presentation', () => {
  it('never exposes internal wiring status labels to users', () => {
    expect(coverageDisplayStatus({ status: 'not_wired' })).toBe('Pending data');
    expect(coverageDisplayStatus({ status: 'not_calibrated' })).toBe('Coming soon');
  });

  it('prefers the backend display status', () => {
    expect(coverageDisplayStatus({
      status: 'pending_data',
      displayStatus: 'Awaiting market snapshot',
    })).toBe('Awaiting market snapshot');
  });
});

