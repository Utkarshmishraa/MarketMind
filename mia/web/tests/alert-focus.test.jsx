import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

// T-1261 (owner 22 Oct: "when i click alerts i goto desk but nothing shows -- card should flash which has alert"): the
// top-bar Alerts button opens the Desk on the newest unacknowledged alert (?focus=<id>), 'latest' when the shell holds none.
vi.mock('next/navigation', () => ({ usePathname: () => '/dashboard', useRouter: () => ({ push: () => {} }) }));
const { alertsHref, focusFromSearch } = await import('../components/alerts-global/alert-count');
const { alertBox } = await import('../components/alerts-global/alert-box');

describe('Alerts button focus link (T-1261)', () => {
  it('builds /orchestrator?focus=<id>, latest when none, and reads it back', () => {
    expect(alertsHref('al:p3 STOP')).toBe('/orchestrator?focus=al%3Ap3%20STOP');
    expect(alertsHref(null)).toBe('/orchestrator?focus=latest');
    expect(focusFromSearch('?focus=al%3Ap3%20STOP')).toBe('al:p3 STOP');
    expect(focusFromSearch('')).toBeNull();
  });

  it('T-1399: each Alert box item carries the id the Desk focuses (alert key, or the idea id for a new idea)', () => {
    const now = Date.parse('2026-10-23T12:03:00+05:30');
    const box = alertBox({now, monitor: {alerts: [], active: [], alerts_derived: [], queue: {items: [{event_id: 'i-1', tradingsymbol: 'X25NOV100CE'}]}}});
    expect(box.items).toHaveLength(1);
    expect(alertsHref(box.items[0].focus || box.items[0].id)).toBe('/orchestrator?focus=i-1');
  });
});
