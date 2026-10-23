import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {plain, plainCode, plainLabel, plainText, internalTokens} from '../lib/plain-words';
import * as PLAIN from '../lib/ui-core/plain-words.js';

// T-1473: the ONE plain-words map (lib/ui-core/plain-words.js). The web reads it through lib/plain-words; the Desk loads
// the same file as /ui-core/plain-words.js and desk-format.js exposes it as MIA_FMT.plainText, so both sides say the same
// words. Display only: the raw code stays in the tooltip (plain().title).
const require = createRequire(import.meta.url);
const DASH = path.resolve(__dirname, '../../orchestrator/dashboard');

describe('plain words', () => {
  it('says the owner-named codes in words', () => {
    expect(plainCode('NO_RECORDED_REPORTS')).toBe('no report yet');
    expect(plainCode('WORKER_RUNNING')).toBe('running');
    expect(plainCode('UNCALIBRATED')).toBe('not yet tested on past data');
    expect(plainCode('KITE_LIVE')).toBe('live Kite data');
    expect(plainCode('HELD_BACKTEST')).toBe('held back by the backtest check');
    expect(plainCode('CONDITION_CLEARED')).toBe('condition cleared');
    expect(plainCode('fetch_timeout_cancelled')).toBe('timed out');
    expect(plainLabel('STAGED_BREAKOUT')).toBe('Staged breakout');
  });
  it('rewrites config files and field paths inside a sentence and keeps the raw text for the tooltip', () => {
    expect(plainText('enforcement unknown risk.yaml option_quality.min_option_volume')).toBe('enforcement unknown risk settings: minimum option volume');
    expect(plainText('the plan exit time (early_exit.yaml time_stop.last_exit_ist)')).toBe('the plan exit time (exit-time settings: last exit time (IST))');
    expect(plainText('Source: Tracker day.closed_net · day.trades')).toBe("Source: Tracker today's closed trades · trades");
    expect(plainText('paper-ledger cells[].n vs min_n')).toBe('paper-ledger sample size vs minimum sample');
    expect(plain('score neutral · not measured')).toEqual({text: 'score neutral · not yet tested on past data', title: 'score neutral · not measured'});
    expect(plain('Kite mark × quantity')).toEqual({text: 'Kite mark × quantity', title: undefined});
  });
  it('leaves tickers, contracts and the allowed trading words alone', () => {
    const ok = 'NIFTY 25200 CE · BANKNIFTY · SENSEX · GTT · LTP · P&L · IST · SHADOW mode · OI · VIX · F&O · NIFTY26OCT25200CE · economictimes.com';
    expect(plainText(ok)).toBe(ok);
    expect(internalTokens(ok)).toEqual([]);
  });
  it('the forbidden list names what the sweeps reject', () => {
    expect(internalTokens('NO_RECORDED_REPORTS · time_facts · UNVALIDATED · RELIANCE · name match · unversioned'))
      .toEqual(['NO_RECORDED_REPORTS', 'time_facts', 'UNVALIDATED', 'name match', 'unversioned']);
    expect(internalTokens(plainText('NO_RECORDED_REPORTS · time_facts · UNVALIDATED · score · not measured · unversioned'))).toEqual([]);
  });
});

describe('Desk parity', () => {
  it('desk-format.js says the same words as the web (one source)', () => {
    globalThis.MIA_PLAIN = PLAIN;   // what the Desk page's module script does
    const F = require(path.join(DASH, 'desk-format.js'));
    for (const s of ['NO_RECORDED_REPORTS', 'gross: SINCE_ENTRY_FILLS_FIFO_V1 · charges: MIA_ESTIMATE_COSTS_YAML', 'early_exit.yaml time_stop.last_exit_ist', 'UNCALIBRATED'])
      expect(F.plainText(s)).toBe(plainText(s));
  });
  it('the Desk page hands the shared file to its classic scripts', () => {
    const html = readFileSync(path.join(DASH, 'index.html'), 'utf8');
    expect(html).toMatch(/<script type="module">[^<]*import \* as P from '\/ui-core\/plain-words\.js'; globalThis\.MIA_PLAIN = P;<\/script>/);
  });
  it('no Desk source string shows a raw config file or field path in its visible wording', () => {
    // the strings T-1473 rewrote stay rewritten (comments and tooltips are not visible text)
    const src = ['desk-review.js', 'desk-model.js'].map(f => readFileSync(path.join(DASH, f), 'utf8')).join('\n');
    expect(src).not.toMatch(/'the plan exit time \(early_exit\.yaml time_stop\)/);
    expect(src).not.toMatch(/thresholds are UNCALIBRATED configuration values/);
    expect(src).not.toMatch(/UNCALIBRATED defaults, not alerts/);
  });
});
