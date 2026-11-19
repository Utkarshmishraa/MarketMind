// T-4218 (live 19 Nov 2026 after the release): News rows said "move n/a" with the reason on hover only, and the Feed tile
// said "Partial · 2 failed" without a name; the AI settings rows said "not set" beside "Blocks" for a value the ideas
// service could not read. Simulated rows in the services' shape. Fails on the old code.
// @vitest-environment node
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import {Move} from '../components/ai/news/NewsBoard';
import {groupBySymbol, moveWhyShort, MOVE_UNAVAILABLE, OTHER_NOT_PRICED} from '../components/ai/news/priority';
import {mapStory} from '../components/ai/news/model';
import {failedNamesLine} from '../components/ai/news/news-screens';
import {enforcementChip} from '../components/settings/model';
import {settingValue} from '../components/system/model';

describe('a move that is not known says why beside "move n/a"', () => {
  it('words for each reason the page knows', () => {
    expect(moveWhyShort('No price of SBIN came back from Kite.')).toBe('no quote');
    expect(moveWhyShort('The market is closed and no close of IRFC from the last session is stored.')).toBe('no close stored');
    expect(moveWhyShort('The price of RECLTD is still being read.')).toBe('not read yet');
    expect(moveWhyShort('The price read failed, so the move of TATAPOWER is not known.')).toBe('price read failed');
    expect(moveWhyShort(OTHER_NOT_PRICED)).toBe('not priced here');
    expect(moveWhyShort('')).toBe('not read yet');
    expect(moveWhyShort(MOVE_UNAVAILABLE)).toBe('not read yet');
  });
  it('is drawn on the row, not only on hover', () => {
    const html = renderToStaticMarkup(<Move pct={null} reason="No price of SBIN came back from Kite." />);
    expect(html).toContain('move n/a · no quote');
    expect(html).toContain('title="No price of SBIN came back from Kite."');
  });
  it('a held stock the page has no note for says it has not been read, never a bare "move today not available"', () => {
    const story = mapStory({id: 'a', title: 'SBI profit rises', url: 'https://x.test/a', publishedAt: '2026-11-19T04:00:00Z', tickers: ['SBIN'], region: 'IN'} as any, Date.parse('2026-11-19T05:00:00Z'));
    const view = groupBySymbol([story], {holdings: ['SBIN']});
    expect(view.mine[0].move).toMatchObject({pct: null, reason: 'The price of SBIN has not been read yet.'});
  });
});

describe('the Feed tile names the failed feeds', () => {
  it('first three and how many more', () => {
    const f = (source: string) => ({source} as any);
    expect(failedNamesLine([f('Google India Feed 003'), f('NSE board meetings')])).toBe('Google India Feed 003, NSE board meetings');
    expect(failedNamesLine([f('A'), f('B'), f('C'), f('D'), f('E')])).toBe('A, B, C +2 more');
  });
});

describe('settings rows do not claim "Blocks" without a gate, and say what an unread value is', () => {
  it('an enforced setting that is not a gate check is "In use by code"', () => {
    for (const id of ['ai.extract_enabled', 'ops.freeze_start']) {
      expect(enforcementChip({id, enforcement: 'ENFORCED'}).label).toBe('In use by code');
    }
    expect(enforcementChip({id: 'rules.max_spread_pct', enforcement: 'ENFORCED'}, {non_overridable_checks: [], min_override_chars: 20}).label)
      .toMatch(/^Blocks · unless you write a reason/);   // a gate check still says it
  });
  it('a value with nothing read and no default says that, never a bare "not set"', () => {
    expect(settingValue({id: 'ai.x', display: 'not set', value: null, origin: 'default (not set)'}).text).toBe('Not set · no default is recorded for it');
    expect(settingValue({id: 'ai.y', display: 'not set', value: null, origin: 'missing from file'}).text).toBe('Missing from its settings file');
    expect(settingValue({id: 'k', secret: true, secret_set: false}).text).toBe('not set');   // a secret stays set / not set
  });
  it('T-3814: an unset value with a registry default says the default, in plain words (the 19 Nov AI page rows)', () => {
    expect(settingValue({id: 'ops.ai_on_use', display: 'not set', value: null, origin: 'missing from file', default: '1', unit: '0 or 1'}).text)
      .toBe('On by default (the settings file does not set it)');
    expect(settingValue({id: 'ops.ai_idle_stop_minutes', display: 'not set', value: null, origin: 'missing from file', default: '20', unit: 'minutes'}).text)
      .toBe('20 minutes by default (the settings file does not set it)');
  });
});
