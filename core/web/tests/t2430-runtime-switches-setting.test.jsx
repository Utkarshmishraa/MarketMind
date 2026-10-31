// T-2430 (owner 31 Oct 2026): the two live option-bar switches are flipped in System › Storage and settings › Every
// setting, next to the daily-loss limit, through POST /api/ideas/ui-prefs/switches/<name> (owner only; applies within a
// minute, no deploy). The row shows the effective value and who changed it when. Fails on the old code: no switch
// controls, path or body existed. SIMULATED answers; fetch is a stub; nothing reaches a service.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {SWITCHES_PATH, buildControls, switchBody} from '../lib/session-controls.js';
import {settingsGroups} from '../components/system/model.js';
import {SettingsList, saveSwitch} from '../components/system/EverySetting.jsx';

const SWITCHES = {
  option_bars_source: {value: 'measure', default: 'stream', source: 'owner (System > Every setting)',
    set_at: '2026-11-02T04:10:00+00:00', set_by: 'owner on this PC', previous: 'stream',
    choices: ['kite_history', 'measure', 'stream']},
  option_bars_lease_picks: {value: true, default: true, source: 'core/config/ideas.yaml', set_at: null, set_by: null,
    previous: null, choices: [true, false]},
};

describe('the live option-bar switches (owner only, no deploy)', () => {
  it('sit right after the daily-loss limit and show the effective value, who changed it and when', () => {
    const rows = buildControls({dayLoss: {value: null}, switches: SWITCHES});
    const ids = rows.map(r => r.id);
    expect(ids.slice(ids.indexOf('day-loss'), ids.indexOf('day-loss') + 3)).toEqual(['day-loss', 'option-bars', 'lease-picks']);
    const bars = rows.find(r => r.id === 'option-bars');
    expect(bars).toMatchObject({name: 'Option bars from', writable: true, selected: 'measure', switchName: 'option_bars_source',
      choices: ['kite_history', 'measure', 'stream']});
    expect(bars.value).toBe('Measure · changed 2026-11-02 04:10 UTC by owner on this PC (was Live stream)');
    expect(bars.affects).toMatch(/Applies at once \(within a minute\), no deploy\./);
    const picks = rows.find(r => r.id === 'lease-picks');
    expect(picks).toMatchObject({name: 'Subscribe the fast pass\'s contracts', selected: 'on', state: 'on', choices: ['on', 'off']});
    expect(picks.value).toBe('On · from the settings file (not changed here yet)');
    expect(picks.affects).toMatch(/Applies at once \(within a minute\), no deploy\./);
  });
  it('an unreadable endpoint is read-only and says so (never a guessed value)', () => {
    for (const id of ['option-bars', 'lease-picks']) {
      expect(buildControls({switches: null}).find(r => r.id === id)).toMatchObject({writable: false, readOnly: 'no-endpoint', state: 'unknown'});
      expect(buildControls({}).find(r => r.id === id).value).toBe('checking…');
    }
  });
  it('the body: only the switch\'s own choices; on / off become true / false', () => {
    expect(switchBody('option_bars_source', 'stream')).toEqual({value: 'stream', source: 'web'});
    expect(switchBody('option_bars_lease_picks', 'off')).toEqual({value: false, source: 'web'});
    expect(() => switchBody('option_bars_source', 'engine')).toThrow(/Kite history, Measure, Live stream/);
    expect(() => switchBody('anything', 'on')).toThrow();
  });
  it('a change posts to ui-prefs/switches/<name>; a viewer\'s refusal is said in the server\'s words', async () => {
    const post = vi.fn(async () => new Response(JSON.stringify({value: 'kite_history'}), {status: 200}));
    await saveSwitch('option_bars_source', 'kite_history', post);
    expect(SWITCHES_PATH).toBe('/api/ideas/ui-prefs/switches');
    expect(String(post.mock.calls[0][0])).toMatch(/\/api\/ideas\/ui-prefs\/switches\/option_bars_source$/);
    expect(post.mock.calls[0][1]).toMatchObject({method: 'POST', body: JSON.stringify({value: 'kite_history', source: 'web'})});
    const viewer = vi.fn(async () => new Response(JSON.stringify({detail: 'View only from this device'}), {status: 403}));
    await expect(saveSwitch('option_bars_lease_picks', 'off', viewer)).rejects.toThrow('Not changed: View only from this device');
  });
  it('searching Every setting for "option bars" finds it, drawn as a select with plain choice words', () => {
    const controls = buildControls({switches: SWITCHES});
    expect(settingsGroups([], 'option bars', controls)[0].rows.map(r => r.key)).toContain('control-option-bars');
    expect(settingsGroups([], 'subscribe', controls)[0].rows.map(r => r.key)).toEqual(['control-lease-picks']);
    const html = renderToStaticMarkup(<SettingsList overview={{data: {settings: []}, isError: false, isPending: false}} controls={controls} />);
    expect(html).toMatch(/<select[^>]*aria-label="Option bars from"/);
    expect(html).toContain('>Kite history</option>');
    expect(html).toContain('>Live stream</option>');
    expect(html).toMatch(/data-control="lease-picks"/);
    expect(html).toContain('by owner on this PC (was Live stream)');
  });
});
