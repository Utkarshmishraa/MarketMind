import { createRequire } from 'node:module';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

// T-1261 (owner 22 Oct: "when i click alerts i goto desk but nothing shows -- card should flash which has alert"): the
// top-bar Alerts button opens the Desk on the newest unacknowledged alert (?focus=<id>), 'latest' when the shell holds none.
// Owner decision 30 Oct: action-tier alerts (a new idea, an activated idea) count on the header icon and its click takes
// the Desk to that card (it flashes); with none the rail says "No active alerts". Fails on the old code: the icon only
// toggled the rail (no Desk focus), the summary had no focus id and the Desk focus never matched an idea card (q:<id>),
// so it fell back to another row. SIMULATED data, fixed clock.
vi.mock('next/navigation', () => ({ usePathname: () => '/dashboard', useRouter: () => ({ push: () => {} }) }));
const { alertsHref, focusFromSearch, deskFocusOf, alertsClick, tradeLinkOf, NO_ACTIVE_ALERTS } = await import('../components/alerts-global/alert-count');
const { AlertRow } = await import('../components/alerts-global/AlertBox.jsx');
const { alertBox } = await import('../components/alerts-global/alert-box');
const { alertButtonView } = await import('../lib/ui-core/rail.js');
const { AlertsButton } = await import('../components/shell/Strip');
const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-10-30T05:00:00Z');   // 10:30 IST
const IDEA = { event_id: 'E-1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: '2026-10-30T04:56:00Z',
  payload: { symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 121.68, idea_id: 'I-1',
    contract: { tradingsymbol: 'SIMCO26NOV120CE', option_type: 'CE', lot_size: 100, underlying: 'SIMCO' }, detail: { stop: 100, targets: [150] } },
  risk_gate: { verdict: 'PASS', checks: [] }, desk_action: 'TAKE', why_take: 'Risk checks pass' };
const IDEA_ALERT = { event_id: 'E-1', alert_key: 'k-1', event_type: 'ACTIVATED', category: 'OPTION_IDEA', tier: 'action', event_at: '2026-10-30T04:56:00Z', idea_id: 'I-1',
  tradingsymbol: 'SIMCO26NOV120CE', verification: { ready: true, text: 'Ready, verified' } };
const OTHER = { ...IDEA, event_id: 'E-2', event_at: '2026-10-30T04:58:00Z', payload: { ...IDEA.payload, idea_id: 'I-2', contract: { ...IDEA.payload.contract, tradingsymbol: 'SIMCO26NOV125CE' } } };

describe('Alerts button focus link (T-1261)', () => {
  it('builds /orchestrator?focus=<id>, latest when none, and reads it back', () => {
    expect(alertsHref('al:p3 STOP')).toBe('/orchestrator?focus=al%3Ap3%20STOP');
    expect(alertsHref(null)).toBe('/orchestrator?focus=latest');
    expect(focusFromSearch('?focus=al%3Ap3%20STOP')).toBe('al:p3 STOP');
    expect(focusFromSearch('')).toBeNull();
  });

  it('T-1399: each Alert box item carries the id the Desk focuses (alert key, or the idea id for a new idea)', () => {
    const now = Date.parse('2026-10-23T12:03:00+05:30');
    const alert = {event_id: 'e-1', alert_key: 'k-1', event_type: 'IDEA', category: 'OPTION_IDEA', tier: 'action', event_at: '2026-10-23T12:02:00+05:30', idea_id: 'I', tradingsymbol: 'X25NOV100CE'};
    const box = alertBox({now, monitor: {alerts: [alert], active: [], alerts_derived: [], queue: {items: [{event_id: 'i-1', tradingsymbol: 'X25NOV100CE', desk_action: 'TAKE', payload: {idea_id: 'I'}}]}}});
    expect(box.items).toHaveLength(1);
    expect(alertsHref(box.items[0].focus || box.items[0].id)).toBe('/orchestrator?focus=i-1');
  });
});

describe('T-1261 owner decision 30 Oct: an action-tier alert drives the header icon and the Desk focus', () => {
  const box = alertBox({ now: NOW, monitor: { alerts: [IDEA_ALERT], active: [], alerts_derived: [], queue: { items: [IDEA] } } });
  const summary = { open: box.needYou, critical: box.critical, state: box.state, focus: deskFocusOf(box.items) };

  it('one activated idea counts 1 on the icon and its focus is that idea', () => {
    expect(alertButtonView(summary).count).toBe('1');
    expect(summary.focus).toBe('E-1');
  });

  it('the icon carries the link to that card; nothing waiting carries none', () => {
    expect(renderToStaticMarkup(<AlertsButton alerts={summary} open={false} onClick={() => {}} />)).toContain('data-focus="/orchestrator?focus=E-1"');
    expect(renderToStaticMarkup(<AlertsButton alerts={{ open: 0, critical: 0, state: 'ok', focus: null }} open={false} onClick={() => {}} />)).not.toContain('data-focus');
  });

  it('opening the rail elsewhere goes to the Desk card; on the Desk it focuses in place; closing or nothing waiting never moves the page', () => {
    // T-2428: the rail opens and stays open through the page change to the Desk ('go')
    expect(alertsClick(summary, false, '/dashboard')).toEqual({ rail: 'go', href: '/orchestrator?focus=E-1', event: null });
    expect(alertsClick(summary, false, '/orchestrator')).toEqual({ rail: 'toggle', href: null, event: 'E-1' });
    expect(alertsClick(summary, true, '/dashboard')).toEqual({ rail: 'toggle', href: null, event: null });
    expect(alertsClick({ ...summary, focus: null }, false, '/dashboard')).toEqual({ rail: 'toggle', href: null, event: null });
    expect(NO_ACTIVE_ALERTS).toBe('No active alerts');
  });

  it('the Desk focus helper selects that idea card, not another row', () => {
    const desk = M.buildDesk({ session: { mode: 'LIVE', calendar_verified: true }, limits: {},
      monitor: { config: {}, active: [], waiting: [], alerts: [], queue: { items: [IDEA, OTHER], blocked: [], hard_to_exit: [], held: [], notices: [], watch: [] } } }, { now: NOW });
    expect(M.focusTarget(desk, 'E-1', () => false)?.key).toBe('q:E-1');
    expect(M.focusTarget(desk, 'E-2', () => false)?.key).toBe('q:E-2');
  });

  // T-2507 (B2 / Z; old code: every position alert said "Open on Desk", /orchestrator?focus=<id>, and the Desk, which has
  // no trades lane any more, redirected): your trade's alert opens that trade on Trades, by the Desk's own rule
  it('an alert on your trade opens it on Trades; one with no position opens Trades by risk; the rule is the Desk\'s', () => {
    const stop = { event_id: 'e-stop', alert_key: 'k-stop', event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE',
      event_at: '2026-10-30T04:59:30Z', position_id: 'P 7', tradingsymbol: 'SIMCO26NOV120CE' };
    const items = alertBox({ now: NOW, monitor: { alerts: [stop, IDEA_ALERT], active: [], alerts_derived: [], queue: { items: [IDEA] } } }).items;
    const own = items.find(i => i.id === 'k-stop');
    expect(own).toMatchObject({ trade: '/personal-trades?trade=P%207', desk: false });
    expect(own.trade).toBe(M.tradeFocusHref({ row: null, group: { latest: stop } }));
    const html = renderToStaticMarkup(<ul><AlertRow item={own} now={NOW} readOnly /></ul>);
    expect(html).toContain('href="/personal-trades?trade=P%207"');
    expect(html).not.toContain('Open on Desk');
    const idea = items.find(i => i.id === 'k-1');
    expect(idea.desk).toBe(true); expect(idea.trade).toBeFalsy();   // an idea still opens the Desk card
    expect(deskFocusOf(items.filter(i => i.id === 'k-stop'))).toBeNull();   // the header icon never sends your trade to the Desk
    expect(tradeLinkOf({ positionId: '', category: 'PERSONAL_TRADE' })).toBe('/personal-trades?sort=risk');
  });

  it('a critical alert waiting is the icon focus before a newer idea (critical first)', () => {
    expect(deskFocusOf([{ id: 'al:STOP', tier: 'crit', desk: true }, { id: 'idea:E-1', focus: 'E-1', desk: true }])).toBe('al:STOP');
    expect(deskFocusOf([{ id: 'svc', desk: false }])).toBeNull();
  });
});
