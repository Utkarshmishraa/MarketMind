import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

// T-1261 (owner 22 Oct: "when i click alerts i goto desk but nothing shows -- card should flash which has alert"): the
// top-bar Alerts button opens the Desk on the newest unacknowledged alert (?focus=<id>), 'latest' when the shell holds none.
vi.mock('next/navigation', () => ({ usePathname: () => '/dashboard', useRouter: () => ({ push: () => {} }) }));
const { alertsHref, focusFromSearch, newestAlertId, publishAlertCount } = await import('../components/alerts-global/alert-count');
const { AlertsButton } = await import('../components/shell/Strip.jsx');

describe('Alerts button focus link (T-1261)', () => {
  it('picks the newest banner alert (smallest age), the first when no age is known', () => {
    expect(newestAlertId([{ id: 'a', ageS: 90 }, { id: 'b', ageS: 5 }, { id: 'c', ageS: 40 }])).toBe('b');
    expect(newestAlertId([{ id: 'x' }, { id: 'y' }])).toBe('x');
    expect(newestAlertId([])).toBeNull();
    expect(newestAlertId(null)).toBeNull();
  });

  it('builds /orchestrator?focus=<id>, latest when none, and reads it back', () => {
    expect(alertsHref('al:p3 STOP')).toBe('/orchestrator?focus=al%3Ap3%20STOP');
    expect(alertsHref(null)).toBe('/orchestrator?focus=latest');
    expect(focusFromSearch('?focus=al%3Ap3%20STOP')).toBe('al:p3 STOP');
    expect(focusFromSearch('')).toBeNull();
  });

  it('the button links to the alerted card, not the bare Desk', () => {
    publishAlertCount(2, 'al-crit');
    // server rendering reads the server snapshot (no alert), so the link asks the Desk for its newest alert
    const html = renderToStaticMarkup(<AlertsButton />);
    expect(html).toContain('href="/orchestrator?focus=latest"');
    expect(html).not.toMatch(/href="\/orchestrator"/);
  });
});
