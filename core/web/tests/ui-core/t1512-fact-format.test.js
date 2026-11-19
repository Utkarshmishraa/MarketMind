// T-1512: the one card-detail formatter (lib/ui-core/fact-format.ts) shared by the Desk and the web. Fails on the old
// code: the module did not exist, and the Desk printed the owner's examples as raw dumps.
import {describe, expect, it} from 'vitest';
import {durationWords, fact, factValue, factsFrom, isoText, kpiBasisFacts, markdownBlocks, markdownPlain, splitFacts} from '../../lib/ui-core/fact-format';
import {internalTokens} from '../../lib/ui-core/plain-words.js';

const NOW = Date.parse('2026-10-23T09:50:00Z');   // 15:20 IST

describe('factValue: codes, status words, numbers and dumps', () => {
  it('says the owner-reported live dumps in words', () => {
    const cases = {
      'HOLD · STAGED_BREAKDOWN is UNPROVEN · mode enforce_negative': 'Held back, staged breakdown is not proven, mode holds back only ideas whose backtest loses money after costs',
      'T1_BEFORE_STOP': 'Target 1 before the stop',
      'T1 BEFORE STOP': 'Target 1 before the stop',
      'STOP_FIRST': 'Stop hit first',
      'UNAVAILABLE (no server sizing)': 'Not available: no server sizing',
      'no live quote · chase limit not in this payload': 'No live quote, chase limit not sent with this card',
      'family STAGED_BREAKDOWN PE · n 29279 · T1 55.0% · -₹355/lot': 'Family staged breakdown PE, n 29,279, T1 55.0%, −₹355 per lot',
      'ENDED · LAPSED': 'Ended, lapsed',
      'TREND_DOWN': 'Trend down',
      'backtest_gate allow_override': 'Backtest gate override allowed',
    };
    for (const [raw, want] of Object.entries(cases)) expect(factValue(raw), raw).toBe(want);
  });
  it('leaves names, sides and honest labels alone', () => {
    expect(factValue('BUY CE · bullish')).toBe('BUY CE, bullish');
    expect(factValue('SIMULATED NIFTY 25100 CE')).toBe('SIMULATED NIFTY 25100 CE');
    expect(factValue('SHADOW mode, OI 5,200 lots')).toBe('SHADOW mode, OI 5,200 lots');
    expect(factValue('360ONE NOV 1020 CE')).toBe('360ONE NOV 1020 CE');
  });
  it('turns machine text into a trader clock and durations', () => {
    expect(factValue('quote 24327 s old (limit 90 s)', '', NOW)).toBe('Quote 6 h 45 min old (limit 90 s)');
    expect(factValue('as of 2026-10-23T09:44:53.709565+00:00', '', NOW)).toBe('As of 15:14 IST');
    expect(isoText('2026-10-22T09:44:00Z', NOW)).toBe('22 Oct 15:14 IST');
    expect(factValue('rule equity-breakout-v1@3f2a9c')).toBe('Rule equity breakout (version 1)');
    expect(factValue('log line [truncated 1263 chars]')).toBe('Log line (1,263 more characters not shown)');
    expect(durationWords(45)).toBe('45 s');
    expect(durationWords(200000)).toBe('2 d 7 h');
  });
  it('formats numbers with their unit and says a missing value', () => {
    expect(factValue(285000, '₹')).toBe('₹2,85,000');
    expect(factValue(-62.7, '₹')).toBe('−₹62.7');
    expect(factValue(1.234, '%')).toBe('1.2%');
    expect(factValue(4518.4, 'price')).toBe('4,518.40');
    expect(factValue(null)).toBe('Not available');
  });
});

describe('fact rows', () => {
  it('the row model: label in words, calm tone for a normal state, the raw text as the hint', () => {
    const r = fact({label: 'stop_atr', value: 'UNAVAILABLE: IV unavailable', tone: ''});
    expect(r).toEqual({label: 'Stop distance (ATR multiple)', value: 'Not available: IV unavailable', unit: '', tone: 'calm', hint: 'UNAVAILABLE: IV unavailable'});
    expect(fact({label: 'Risk', value: 'BLOCKED', tone: 'crit'}).tone).toBe('crit');
  });
  it('key-value data becomes readable rows (no codes, no snake_case)', () => {
    const rows = factsFrom({min_option_oi: 50000, enabled: true, idea_gate: {mode: 'enforce_negative'}, note: null});
    const text = rows.map(r => `${r.label} ${r.value}`).join(' | ');
    expect(internalTokens(text)).toEqual([]);
    expect(rows.find(r => /oi/i.test(r.label)).value).toBe('50,000');
    expect(rows.find(r => r.value === 'Yes')).toBeTruthy();
  });
  it('a collapsed card keeps 2-4 facts and groups the rest under headings', () => {
    const rows = ['a', 'b', 'c', 'd', 'e', 'f'].map(k => ({key: k, label: k, value: k}));
    const s = splitFacts(rows, {face: rows.slice(0, 2), groupOf: r => (r.key < 'e' ? 'Checks' : 'Context')});
    expect(s.face.map(r => r.key)).toEqual(['a', 'b']);
    expect(s.groups).toEqual([{title: 'Checks', rows: rows.slice(2, 4)}, {title: 'Context', rows: rows.slice(4)}]);
  });
  it('the KPI drawer facts: source in words with the raw field as the hint, time without "updated"', () => {
    const rows = kpiBasisFacts({id: 'open', label: 'Open trades', source: 'Tracker day.closed_net', reason: 'TRACKER_DOWN since 12:01', help: 'how many'}, {tone: 'info', exact: 'updated 11:30:00'});
    const by = Object.fromEntries(rows.map(r => [r.key, r]));
    expect(by.source.value).toBe("Tracker today's closed trades");
    expect(by.source.hint).toBe('Tracker day.closed_net');
    expect(by.asof.value).toBe('11:30:00');
    expect(by.reason.value).toBe('Tracker down since 12:01');
    expect(rows.map(r => r.value).join(' ')).not.toMatch(/·|_/);
  });
  it('T-3965: the second figure is named by what it is, "Change" only for a signed move', () => {
    const label = change => kpiBasisFacts({id: 'x', label: 'X', change}).find(r => r.key === 'change').label;
    expect(label('13 of 371')).toBe('Count');
    expect(label('1 in 20')).toBe('Share');
    expect(label('+1.2%')).toBe('Change');
    expect(label('−₹450')).toBe('Change');
    expect(label('typical')).toBe('Detail');
  });
});

describe('AI text as simple, safe markdown', () => {
  const text = '**Why it fired:** the price broke the high.\n\n- **Check** the stop at 70\n- Data quality: *fine*\n\n1. first\n2. second\n<script>alert(1)</script>';
  it('parses bold, bullet and numbered lists; no markdown symbol survives', () => {
    const b = markdownBlocks(text);
    expect(b[0]).toEqual({type: 'p', parts: [{text: 'Why it fired:', bold: true}, {text: ' the price broke the high.', bold: false}]});
    expect(b[1].type).toBe('ul'); expect(b[1].items.length).toBe(2); expect(b[1].items[0][0]).toEqual({text: 'Check', bold: true});
    expect(b[2]).toEqual({type: 'ol', items: [[{text: 'first', bold: false}], [{text: 'second', bold: false}]]});
    const all = JSON.stringify(b);
    expect(all).not.toMatch(/\*\*|\*fine\*|__/);
  });
  it('HTML in the text stays text (never markup)', () => {
    const last = markdownBlocks(text).pop();
    expect(last.type).toBe('p');
    expect(last.parts[0].text).toBe('<script>alert(1)</script>');
    expect(markdownPlain('**Why:** x')).toBe('Why: x');
  });
});
