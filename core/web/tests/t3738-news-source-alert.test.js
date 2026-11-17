// T-3738 (committee N-2; SEBI's feed listed nothing all of 16 Nov 2026): an official news source with no good read in
// session is one alert in the ONE alert box: one plain sentence (which source, its last good time), no Desk link, no
// Restart, and SILENT: it is not act now, a service down or lost capture, so it never rings, speaks or notifies.
// Old code: the shell had no NEWS_SOURCE_SILENT event, so a `feed` row was never listed. SIMULATED payload, fixed clock.
import {describe, expect, it} from 'vitest';
import {evaluate, shellSounds, soundsToPlay} from '../components/alerts-global/model';
import {alertBox} from '../components/alerts-global/alert-box';
import {spokenContract} from '../components/alerts-global/alert-voice';

const NOW = Date.parse('2026-11-18T05:00:00Z');   // 10:30 IST
const TITLE = 'SEBI updates: no good read since Tue 17 Nov 15:02; its newer stories may be missing from News';
const row = {event_id: 'ns-1', alert_key: 'A-NS', event_type: 'NEWS_SOURCE_SILENT', tier: 'action', category: 'DATA',
  event_at: '2026-11-18T04:55:00Z', title: TITLE,
  feed: {source: 'sebi-updates', name: 'SEBI updates', last_good_at: '2026-11-17T09:32:00+00:00', silent_minutes: 75,
    what: 'Information about the news feed only; ideas and alerts are unchanged.'}};
const monitor = {view: 'alerts', alerts: [row], active: [], alerts_derived: [], queue: {items: []}};

describe('T-3738 an official news source silent in session is one silent alert', () => {
  it('is planned with no sound and no banner', () => {
    const {effects} = evaluate({monitor, now: NOW});
    const e = effects.find((x) => x.event === 'NEWS_SOURCE_SILENT');
    expect(e).toMatchObject({id: 'A-NS', severity: 'warn', sound: null});
    expect(e.banner).toBeFalsy();
    expect(soundsToPlay(effects)).toEqual([]);
    expect(shellSounds(effects)).toEqual([]);
    expect(spokenContract({...e, event: 'NEWS_SOURCE_SILENT'})).toBe('');
  });
  it('is listed in the alert box in plain words naming the source, with no Desk link, trade or Restart', () => {
    const item = alertBox({monitor, now: NOW}).items.find((i) => i.id === 'A-NS');
    expect(item).toMatchObject({word: 'NEWS FEED', contract: 'SEBI updates', desk: false, kind: 'system', actNow: false});
    expect(item.line).toContain('no good read since Tue 17 Nov 15:02');
    expect(item.what).toContain('ideas and alerts are unchanged');
    expect(item.service).toBeUndefined();
    expect(item.trade).toBeUndefined();
  });
});
