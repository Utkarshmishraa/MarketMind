// T-2509 W (owner 31 Oct 2026: "ADD a warning-only personal daily-loss limit"): the limit is set in System › Storage and
// settings › Every setting, beside the alerts-per-day cap, through POST /api/orchestrator/ui-prefs/day-loss (empty clears
// it). The words say it only warns and never blocks. Fails on the old code: no day-loss control, path or input existed.
// SIMULATED answers; fetch is a stub; nothing reaches a service.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {DAY_LOSS_PATH, buildControls, dayLossBody} from '../lib/session-controls.js';
import {settingsGroups} from '../components/system/model.js';
import {SettingsList, saveDayLoss} from '../components/system/EverySetting.jsx';

const LIMIT = {value: 6000, set_at: '2026-10-31T10:00:00+00:00', source: 'System'};

describe('the daily-loss limit control (warning only)', () => {
  it('is a writable control beside the alert cap, worded as a warning that never blocks', () => {
    const rows = buildControls({alertCap: {value: 20, choices: [20]}, dayLoss: LIMIT});
    const ids = rows.map(r => r.id);
    expect(ids.indexOf('day-loss')).toBe(ids.indexOf('alert-cap') + 1);
    const row = rows.find(r => r.id === 'day-loss');
    expect(row).toMatchObject({writable: true, state: 'on', input: 'rupees', selected: '6000'});
    expect(row.value).toMatch(/^₹6,000 per day · set 2026-10-31 10:00 UTC from System$/);
    expect(row.affects).toMatch(/only warns: it never blocks, gates or sizes a trade/);
    expect(buildControls({dayLoss: {value: null}}).find(r => r.id === 'day-loss')).toMatchObject({state: 'off', value: 'No limit', selected: ''});
  });
  it('an unreadable endpoint is read-only and says so (never a guessed value)', () => {
    expect(buildControls({dayLoss: null}).find(r => r.id === 'day-loss')).toMatchObject({writable: false, readOnly: 'no-endpoint', state: 'unknown'});
    expect(buildControls({}).find(r => r.id === 'day-loss').value).toBe('checking…');
  });
  it('the body: rupees more than 0, commas and ₹ allowed; empty clears it; anything else is refused', () => {
    expect(dayLossBody('')).toEqual({value: null, source: 'web'});
    expect(dayLossBody('₹6,000')).toEqual({value: 6000, source: 'web'});
    for (const bad of ['0', '-5', 'abc']) expect(() => dayLossBody(bad), bad).toThrow(/more than 0/);
  });
  it('Save posts to ui-prefs/day-loss; the server\'s refusal is said in its words', async () => {
    const post = vi.fn(async () => new Response(JSON.stringify({value: 6000}), {status: 200}));
    await saveDayLoss('6000', post);
    expect(DAY_LOSS_PATH).toBe('/api/orchestrator/ui-prefs/day-loss');
    expect(String(post.mock.calls[0][0])).toMatch(/\/api\/orchestrator\/ui-prefs\/day-loss$/);
    expect(post.mock.calls[0][1]).toMatchObject({method: 'POST', body: JSON.stringify({value: 6000, source: 'web'})});
    const refuse = vi.fn(async () => new Response(JSON.stringify({detail: 'value must be more than 0'}), {status: 422}));
    await expect(saveDayLoss('5', refuse)).rejects.toThrow('Daily loss limit not changed: value must be more than 0');
  });
  it('searching Every setting for "daily loss" finds it, drawn as a rupees input with Save', () => {
    const controls = buildControls({dayLoss: LIMIT});
    expect(settingsGroups([], 'daily loss', controls)[0].rows.map(r => r.key)).toEqual(['control-day-loss']);
    const html = renderToStaticMarkup(<SettingsList overview={{data: {settings: []}, isError: false, isPending: false}} controls={controls} />);
    expect(html).toMatch(/<form[^>]*data-control="day-loss"/);
    expect(html).toMatch(/<input[^>]*aria-label="Daily loss limit \(warning only\)"[^>]*value="6000"/);
    expect(html).toContain('never blocks, gates or sizes a trade');
  });
});
