import { describe, expect, it } from 'vitest';

import { getDashboardHeaderTime } from '../lib/dashboard-time.js';

describe('dashboard header time', () => {
  it('formats greeting in India time instead of local machine time', () => {
    const { greeting, dateStr } = getDashboardHeaderTime(new Date('2026-07-30T20:30:00.000Z'));

    expect(greeting).toBe('Good morning');
    expect(dateStr).toBe('Friday, 31 July 2026');
  });

  it('returns evening greeting for late India hours', () => {
    const { greeting } = getDashboardHeaderTime(new Date('2026-07-31T13:30:00.000Z'));

    expect(greeting).toBe('Good evening');
  });
});

