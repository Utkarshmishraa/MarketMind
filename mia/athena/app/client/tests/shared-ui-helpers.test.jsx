import {afterEach, describe, expect, it, vi} from 'vitest';
import {createLearnPreference} from '../components/ui/learn-preference';
import WarningTooltip from '../components/ui/WarningTooltip';
import {renderToStaticMarkup} from 'react-dom/server';
import {getJson} from '../lib/get-json';
import {nestedYamlValue} from '../lib/nested-yaml-value';
import {createLineSeriesAdder} from '../lib/chart-line-series';
import {loadMergedPreference} from '../lib/load-merged-preference';

afterEach(() => vi.unstubAllGlobals());

describe('shared page helpers', () => {
  it('keeps Learn values isolated by page key and fails safely when storage throws', () => {
    const dash = createLearnPreference('mia.dash.learn');
    const shell = createLearnPreference('mia.shell.learn');
    const values = new Map();
    const storage = {getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value)};
    expect(dash.readLearn(storage)).toBe(false);
    dash.writeLearn(true, storage);
    expect(dash.readLearn(storage)).toBe(true);
    expect(shell.readLearn(storage)).toBe(false);
    const mi = createLearnPreference('marketmind.mi.v2.learn', {enabledValue: '1', disabledValue: '0'});
    mi.writeLearn(true, storage);
    expect(values.get('marketmind.mi.v2.learn')).toBe('1');
    expect(mi.readLearn(storage)).toBe(true);
    expect(createLearnPreference('x').readLearn({getItem() { throw new Error('blocked'); }})).toBe(false);
  });

  it('shares the warning tooltip markup and its accessible description link', () => {
    const html = renderToStaticMarkup(<WarningTooltip warning="Read only" className="outer" tooltipClassName="tip">
      <button type="button">Open</button>
    </WarningTooltip>);
    const id = html.match(/aria-describedby="([^"]+)"/)?.[1];
    expect(id).toBeTruthy();
    expect(html).toContain(`<span id="${id}" role="tooltip" class="tip">Read only</span>`);
  });

  it('keeps the shared timed JSON helper response and failure contract', async () => {
    const fetch = vi.fn().mockResolvedValue({ok: true, json: async () => ({value: 7})});
    vi.stubGlobal('fetch', fetch);
    await expect(getJson('/fixture', 250)).resolves.toEqual({value: 7});
    expect(fetch).toHaveBeenCalledWith('/fixture', expect.objectContaining({cache: 'no-store', signal: expect.any(AbortSignal)}));

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ok: false, status: 503, json: async () => ({detail: 'offline'})}));
    await expect(getJson('/fixture')).rejects.toThrow('offline');
  });

  it('honors caller abort signals while retaining the default timeout', async () => {
    const fetch = vi.fn((_url, {signal}) => new Promise((resolve, reject) => {
      signal.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), {name: 'AbortError'})), {once: true});
    }));
    vi.stubGlobal('fetch', fetch);
    const caller = new AbortController();
    const pending = getJson('/fixture', caller.signal);
    caller.abort();
    await expect(pending).rejects.toThrow('aborted');
    expect(fetch).toHaveBeenCalledWith('/fixture', expect.objectContaining({signal: expect.any(AbortSignal)}));
  });

  it('keeps nested config parsing behavior in one implementation', () => {
    const yaml = 'zerodha:\n  mis_square_off_ist:\n    fo: "15:26" # broker\n    cas: "15:12"\nrisk:\n  entry:\n    time: "14:45"\n';
    expect(nestedYamlValue(yaml, 'zerodha', 'mis_square_off_ist', 'fo')).toBe('15:26');
    expect(nestedYamlValue(yaml, 'zerodha', 'mis_square_off_ist', 'missing')).toBeNull();
  });

  it('shares chart line defaults and safely merges local chart preferences', () => {
    const chart = {addSeries: vi.fn((type, options, pane) => ({type, options, pane}))};
    const addLine = createLineSeriesAdder(chart, 'LineSeries');
    expect(addLine('#abc', 2, 3, {lineStyle: 2})).toEqual({
      type: 'LineSeries', options: {color: '#abc', lineWidth: 2, priceLineVisible: false,
        lastValueVisible: false, crosshairMarkerVisible: false, lineStyle: 2}, pane: 3,
    });
    expect(loadMergedPreference('chart', {range: '1D', overlays: []}, {
      getItem: () => '{"range":"1W"}',
    })).toEqual({range: '1W', overlays: []});
    expect(loadMergedPreference('chart', {range: '1D'}, {getItem: () => '{bad'})).toEqual({range: '1D'});
  });
});
