// T-2126 (owner 28 Oct): a service problem is a CRITICAL alert in the ONE alert box, with the siren, what failed, whether
// it was restarted and the owner's Restart button inside the alert, never for the collector in session. Old code: the
// shell's alert rules skipped SERVICE_DOWN rows (no effect, no sound, no row, no button). SIMULATED payloads, fixed
// clock; behaviour only (what is listed, which controls exist), never pixels.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const NOW = Date.parse('2026-10-28T12:33:00Z');   // Wed 28 Oct 18:03 IST, fixed
vi.mock('next/navigation', () => ({usePathname: () => '/dashboard', useRouter: () => ({push: () => {}})}));
vi.mock('../components/ui/use-now', () => ({useNow: () => NOW, useMinuteNow: () => NOW}));
const feed = vi.hoisted(() => ({current: {data: null, error: '', at: null, acks: null, acksError: ''}}));
vi.mock('../components/alerts-global/monitor-feed', () => ({useMonitorFeed: () => feed.current}));
const shell = vi.hoisted(() => ({session: null}));
vi.mock('../lib/shell-session', () => ({useShellSession: () => shell.session, shellSessionSnapshot: () => shell.session,
  onShellSession: () => () => {}, publishShellSession: () => {}}));

const {default: AlertBox} = await import('../components/alerts-global/AlertBox.jsx');
const {evaluate, soundsToPlay, isBannerEffect} = await import('../components/alerts-global/model.js');
const {restartOffer} = await import('../components/alerts-global/service-alerts.js');

const iso = (secAgo) => new Date(NOW - secAgo * 1000).toISOString();
const block = (over = {}) => ({service: 'trades', label: 'Trades', stage: 'restarted', kind: 'container', restarted: true,
  restarted_at: iso(60), restarted_by: 'watchdog', since: iso(180), capture: false, restart_offer: true,
  what: 'unhealthy for 3 runs', ...over});
const alertRow = (over = {}, service = block()) => ({event_id: 'watchdog:trades-1:restarted', alert_key: 'A-SVC',
  event_type: 'SERVICE_DOWN', tier: 'info', category: 'SERVICE', event_at: iso(60),
  title: 'Trades service down - restarted 18:02', service, ...over});
const monitor = (...alerts) => ({view: 'alerts', alerts, active: [], alerts_derived: [], queue: {items: []}});
const render = (data, readOnly = false) => {
  feed.current = {data, error: '', at: NOW, acks: {acks: []}, acksError: ''};
  return renderToStaticMarkup(<AlertBox readOnly={readOnly} onAck={() => {}} />);
};

afterEach(() => { shell.session = null; feed.current = {data: null, error: '', at: null, acks: null, acksError: ''}; });

describe('T-2126 a service alert is critical, sounds once and is listed with what failed', () => {
  it('evaluate plans it with the siren and a banner; a second evaluation of the same firing is not new', () => {
    const {effects} = evaluate({monitor: monitor(alertRow()), now: NOW});
    const svc = effects.find((e) => e.event === 'SERVICE_DOWN');
    expect(svc).toMatchObject({id: 'A-SVC', severity: 'critical', sound: 'siren', isNew: true});
    expect(isBannerEffect(svc)).toBe(true);
    expect(soundsToPlay(effects).map((e) => e.id)).toEqual(['A-SVC']);
    const again = evaluate({monitor: monitor(alertRow()), now: NOW + 30_000, fired: new Set(['A-SVC'])}).effects;
    expect(soundsToPlay(again)).toEqual([]);                                   // one alert per incident: no repeat
    const seen = evaluate({monitor: monitor(alertRow()), now: NOW, acked: (id) => id === 'A-SVC'}).effects;
    expect(soundsToPlay(seen)).toEqual([]);
  });

  it('the box lists it on top with the title, what failed and the Restart button inside the alert', () => {
    const html = render(monitor(alertRow()));
    expect(html).toContain('data-alert="A-SVC"');
    expect(html).toContain('data-tier="crit"');
    expect(html).toContain('Trades service down - restarted 18:02');
    expect(html).toContain('unhealthy for 3 runs');
    expect(html).toContain('data-control="restart"');
    expect(html).toContain('Restart Trades…');
    expect(html).not.toContain('Open on Desk');
  });

  it('no Restart button on a read-only session (the phone) or when the watchdog offered none', () => {
    expect(render(monitor(alertRow()), true)).not.toContain('data-control="restart"');
    const html = render(monitor(alertRow({}, block({restart_offer: false, stage: 'restart_failed'}))));
    expect(html).toContain('data-alert="A-SVC"');
    expect(html).not.toContain('data-control="restart"');
  });
});

describe('T-2126 the collector is never offered a restart in session', () => {
  const collector = block({service: 'live-signals', label: 'Live price collector', capture: true});
  it('hidden while the market is in session or the phase is unknown; shown once it is closed', () => {
    shell.session = {mode: 'LIVE'};
    expect(render(monitor(alertRow({}, collector)))).not.toContain('data-control="restart"');
    shell.session = null;
    expect(render(monitor(alertRow({}, collector)))).not.toContain('data-control="restart"');
    shell.session = {mode: 'CLOSED'};
    expect(render(monitor(alertRow({}, collector)))).toContain('Restart Live price collector…');
  });

  it('restartOffer: a stream incident never; another service in session yes', () => {
    expect(restartOffer(collector, {readOnly: false, session: {mode: 'PRE_OPEN'}})).toBe(null);
    expect(restartOffer({...collector, kind: 'stream'}, {readOnly: false, session: {mode: 'CLOSED'}})).toBe(null);
    expect(restartOffer(block(), {readOnly: false, session: {mode: 'LIVE'}})).toBe('trades');
    expect(restartOffer(block(), {readOnly: undefined, session: {mode: 'LIVE'}})).toBe(null);
  });
});
