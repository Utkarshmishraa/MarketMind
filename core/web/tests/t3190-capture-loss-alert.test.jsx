// T-3190: lost live data is its own alert, CAPTURE_LOSS, in the ONE alert box: plain words (which symbols, how many minutes,
// whether tonight's archive read can repair it), its own urgency (watch: one soft sound, no banner, never the siren) and never
// a Restart button (owner rule: a capture problem is an alert, never an automatic restart). Old code: the server raised it as
// a SERVICE_DOWN with a fake collector block, and the shell had no CAPTURE_LOSS event, so a `capture` row was not listed at
// all. SIMULATED payloads, fixed clock; behaviour only (what is listed, which controls exist), never pixels.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const NOW = Date.parse('2026-11-06T12:01:00Z');   // Fri 6 Nov 17:31 IST, fixed
vi.mock('next/navigation', () => ({usePathname: () => '/dashboard', useRouter: () => ({push: () => {}})}));
vi.mock('../components/ui/use-now', () => ({useNow: () => NOW, useMinuteNow: () => NOW}));
const feed = vi.hoisted(() => ({current: {data: null, error: '', at: null, acks: null, acksError: ''}}));
vi.mock('../components/alerts-global/monitor-feed', () => ({useMonitorFeed: () => feed.current}));
const shell = vi.hoisted(() => ({session: {mode: 'CLOSED'}}));
vi.mock('../lib/shell-session', () => ({useShellSession: () => shell.session, shellSessionSnapshot: () => shell.session,
  onShellSession: () => () => {}, publishShellSession: () => {}}));

const {default: AlertBox} = await import('../components/alerts-global/AlertBox.jsx');
const {evaluate, soundsToPlay, isBannerEffect} = await import('../components/alerts-global/model.js');
const {alertBox} = await import('../components/alerts-global/alert-box.js');
const {captureLossText} = await import('../components/alerts-global/service-alerts.js');
const {urgencyOf} = await import('../lib/urgency.js');
const {glossaryEntry} = await import('../lib/glossary.js');

const iso = (secAgo) => new Date(NOW - secAgo * 1000).toISOString();
const capture = (over = {}) => ({session: '2026-11-06', symbols: ['SIMA', 'SIMB', 'NIFTY 50', 'SIMC'], symbol_count: 4,
  minutes: 366, whole_day: ['SIMA'], repair_tonight: true,
  repair: "Can be repaired tonight: the after-close run reads Kite's minutes for them into the archive.", ...over});
const TITLE = 'Live data lost on Fri 6 Nov: SIMA, SIMB, NIFTY 50 and SIMC, 366 minutes in all (1 missing the whole day). Nothing was restarted.';
const alertRow = (over = {}, block = capture()) => ({event_id: 'cap-1', alert_key: 'A-CAP', event_type: 'CAPTURE_LOSS',
  tier: 'action', category: 'DATA', event_at: iso(60), title: TITLE, capture: block, ...over});
const monitor = (...alerts) => ({view: 'alerts', alerts, active: [], alerts_derived: [], queue: {items: []}});
const render = (data, readOnly = false) => {
  feed.current = {data, error: '', at: NOW, acks: {acks: []}, acksError: ''};
  return renderToStaticMarkup(<AlertBox readOnly={readOnly} onAck={() => {}} />);
};

afterEach(() => { shell.session = {mode: 'CLOSED'}; feed.current = {data: null, error: '', at: null, acks: null, acksError: ''}; });

describe('T-3190 a capture loss is its own alert with its own urgency', () => {
  it('is planned as CAPTURE_LOSS, warn with one soft sound and no banner, never the siren; once per firing', () => {
    const {effects} = evaluate({monitor: monitor(alertRow()), now: NOW});
    const cap = effects.find((e) => e.event === 'CAPTURE_LOSS');
    expect(cap).toMatchObject({id: 'A-CAP', severity: 'warn', isNew: true});
    expect(cap.sound).not.toBe('siren');
    expect(isBannerEffect(cap)).toBe(false);
    expect(effects.some((e) => e.event === 'SERVICE_DOWN')).toBe(false);
    expect(soundsToPlay(effects).map((e) => e.id)).toEqual(['A-CAP']);
    expect(soundsToPlay(evaluate({monitor: monitor(alertRow()), now: NOW + 30_000, fired: new Set(['A-CAP'])}).effects)).toEqual([]);
  });

  it('sits on the watch level of the one urgency scale, not act', () => {
    const [item] = alertBox({monitor: monitor(alertRow()), now: NOW}).items.filter((i) => i.event === 'CAPTURE_LOSS');
    expect(item.tier).toBe('act');                 // the alert box's tier word for warn
    expect(urgencyOf(item.tier)).toBe('watch');
  });
});

describe('T-3190 the box says which symbols, how many minutes and whether tonight repairs it, with no Restart', () => {
  it('lists the title, the count line and the repair line, and no Restart even off-market', () => {
    const html = render(monitor(alertRow()));
    expect(html).toContain('data-alert="A-CAP"');
    expect(html).toContain('data-event="CAPTURE_LOSS"');
    expect(html).toContain('DATA LOST');
    expect(html).toContain('SIMA, SIMB, NIFTY 50 and SIMC, 366 minutes in all');
    expect(html).toContain('4 symbols, 366 minutes lost.');
    expect(html).toContain('Can be repaired tonight');
    expect(html).not.toContain('data-control="restart"');
    expect(html).not.toContain('Restart');
    expect(html).not.toContain('Open on Desk');
  });

  it('says plainly when tonight cannot repair it', () => {
    const block = capture({repair_tonight: false, repair: "Cannot be repaired from the archive tonight: Kite's history returned nothing for 2 of them."});
    const html = render(monitor(alertRow({}, block)));
    expect(html).toContain('Cannot be repaired from the archive tonight');
    expect(captureLossText({symbol_count: 1, minutes: 1, repair_tonight: false})).toBe('1 symbol, 1 minute lost. Cannot be repaired from the archive tonight.');
  });

  it('a CAPTURE_LOSS row without its capture block, or a service block posing as one, is not drawn as a capture alert', () => {
    expect(alertBox({monitor: monitor(alertRow({capture: undefined})), now: NOW}).items.some((i) => i.event === 'CAPTURE_LOSS')).toBe(false);
    const posing = alertRow({capture: undefined, service: {service: 'collector', restart_offer: true}});
    expect(render(monitor(posing))).not.toContain('data-control="restart"');
  });

  it('the glossary explains the term in plain words', () => {
    expect(glossaryEntry('capture-loss')).toMatchObject({term: 'Live data lost'});
  });
});
