import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';
import { BuildupPill } from '../components/market-insight/ui.jsx';
import AtmSignalsTable from '../components/market-insight/AtmSignalsTable.jsx';
import { SignalBlock } from '../components/market-insight/SignalRadarTab.jsx';
import { SmartMoneyBlock } from '../components/market-insight/SmartMoneyTab.jsx';
import { OiSymbolBlock } from '../components/market-insight/OiAnalyticsTab.jsx';
import {
  BUILDUP_KEYS, MODEL_IV_LABEL, PCR_BAND, buildupLabel, changeWindowText, modelIvNote, patternText, pcrBand,
} from '../components/market-insight/lib/labels.js';
import { FIXTURE_RENDERERS, OptionsPrint, SCREEN_DATA } from './market-insight-screen-fixtures.jsx';
import * as F from './market-insight-fixtures.js';
import { CHART_ROWS } from '../components/market-insight/model.js';

// T-898 (Market Insight correctness; audit docs/reviews/2026-10/insight-audit-and-redesign-2026-10-17.md Part A). SIMULATED
// fixtures only. Each case fails on the code before T-898. T-2507: Rules and reference (q4 / ref) open as the 'rules' drawer.
const HERE = path.dirname(fileURLToPath(import.meta.url));
const CORE = path.resolve(HERE, '../..');
const COMPONENTS = path.resolve(HERE, '../components/market-insight');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'")
  .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/\s+/g, ' ');
const noop = () => {};
const actions = new Proxy({}, { get: () => noop });
const UI = { bandWhy: '', aWhy: false, term: '', tour: 0, learn: false };
const base = { session: F.OPEN, now: F.NOW };
const page = (q, over = {}) => renderToStaticMarkup(<OptionsPrint symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q={q}
  strike={null} drawer={over.drawer ?? (['q4', 'ref'].includes(q) ? 'rules' : null)} now={F.NOW} actions={actions} renderers={FIXTURE_RENDERERS} staleAfter={F.CONTEXT_CONFIG.stale_after_seconds}
  ui={UI} data={over.data || SCREEN_DATA} />);
const ADVICE = /\b(BUY|SELL)\b (CE|PE)/;

describe('T-1086 Insight last-session index move', () => {
  it('uses the API close/change/change_pct fields and labels the prior session before open', () => {
    const indices = {...F.INDICES, indices: F.INDICES.indices.map(row => ({...row,
      last: 0, change: 0, percent_change: 0,
      last_session: {date: '2026-10-06', close: 22811.35, change: -77.6, change_pct: -0.34},
    }))};
    const data = {...SCREEN_DATA, session: F.q({...F.CLOSED, current_date_ist: '2026-10-07'}), indices: F.q(indices)};
    // T-1402 (T-1394 2.1): the index level and its last-session move are the Market panel's (one place); the Options page
    // shows the option facts only, so the prior session's close never appears here as a price
    const html = page('q1', {data});
    expect(html).not.toContain('last session · Tue 6 Oct');
    expect(text(html)).not.toMatch(/22,811\.35 ▼|-77\.60 -0\.34%/);
  });
});

describe('T-898 M20: one meaning per build-up colour', () => {
  // The service's reading per leg: market_data/signals.py READING (1 bullish, -1 bearish, 0 closing / non-directional).
  const src = readFileSync(path.join(CORE, 'market_data', 'signals.py'), 'utf8');
  const reading = {};
  for (const m of src.matchAll(/\("(CE|PE)", "([A-Z_]+)"\): \((-?\d), "/g)) reading[`${m[1]}_${m[2]}`] = Number(m[3]);
  const TONE = { 1: 'bull', '-1': 'bear' };

  it('pins every class on both legs to the service reading', () => {
    expect(Object.keys(reading)).toHaveLength(8);
    const expected = {
      CE: { LONG_BUILDUP: 'bull', SHORT_BUILDUP: 'bear', SHORT_COVERING: 'cover', LONG_UNWINDING: 'unwind' },
      PE: { LONG_BUILDUP: 'bear', SHORT_BUILDUP: 'bull', SHORT_COVERING: 'cover', LONG_UNWINDING: 'unwind' },
    };
    for (const side of ['CE', 'PE']) {
      for (const k of BUILDUP_KEYS) {
        const tone = buildupLabel(k, side).tone;
        expect(tone, `${side} ${k}`).toBe(expected[side][k]);
        const dir = reading[`${side}_${k}`];
        expect(tone, `${side} ${k} follows signals.py READING ${dir}`).toBe(TONE[dir] || (k === 'SHORT_COVERING' ? 'cover' : 'unwind'));
      }
    }
    // the old bug: PE short build-up ("consistent with put writing", bullish for the service) was painted bearish
    expect(renderToStaticMarkup(<BuildupPill value="SHORT_BUILDUP" side="PE" />)).toContain('data-tone="ok"');   // UI WP-2: the one chip's tones (lib/labels chipTone)
    expect(renderToStaticMarkup(<BuildupPill value="SHORT_BUILDUP" side="CE" />)).toContain('data-tone="crit"');
    expect(buildupLabel('SHORT_BUILDUP').tone).toBe('neutral');            // no leg: never a guessed direction
    expect(buildupLabel(null, 'PE')).toMatchObject({ name: 'Unclassified', tone: 'neutral' });
  });

  it('the Q2 build-up table paints the PE short build-up like the service reads it', () => {
    const atm = { ...F.ATM, data: [{ ...F.ATM.data[0], strikes_matrix: [{ ...F.ATM.data[0].strikes_matrix[1], put: { ...F.ATM.data[0].strikes_matrix[1].put, buildup: 'SHORT_BUILDUP' } }] }] };
    const html = renderToStaticMarkup(<OptionsPrint symbol="NIFTY" symbols={['NIFTY']} pair="NIFTY_BANKNIFTY" q="q2" strike={null} drawer={null} now={F.NOW}
      actions={actions} renderers={FIXTURE_RENDERERS} staleAfter={180} ui={UI} data={{ ...SCREEN_DATA, atm: F.q(atm) }} />);
    // the Q2 card only: since T-3663 (owner 16 Nov) the chart rows (the option chart's own build-up pills) and then the big tables follow the cards
    const cards = html.slice(0, html.indexOf(`data-card="${CHART_ROWS.oi}"`));
    const pills = [...cards.matchAll(/data-tone="(\w+)"[^>]*title="Short buildup \(backend class\)"/g)].map(m => m[1]);
    expect(pills.sort()).toEqual(['crit', 'ok']);   // the one chip's tones (lib/labels chipTone):                     // CE short build-up bearish, PE short build-up bullish
  });
});

describe('T-898 M4: one PCR band, UNCALIBRATED', () => {
  it('equals the service votes in config/insight_signals.yaml', () => {
    const yaml = readFileSync(path.join(CORE, 'config', 'insight_signals.yaml'), 'utf8');
    const num = key => Number(new RegExp(`^\\s+${key}:\\s*([\\d.]+)`, 'm').exec(yaml)[1]);
    expect([PCR_BAND.bullishAbove, PCR_BAND.bearishBelow]).toEqual([num('pcr_bullish_above'), num('pcr_bearish_below')]);
    expect(PCR_BAND.status).toBe('UNCALIBRATED');
    expect(pcrBand(1.25).text).toBe('Put OI heavier (cut-offs ≥ 1.20 / ≤ 0.80, not yet tested on past data)');
    expect(pcrBand(1.13).text).toBe('Balanced range (cut-offs ≥ 1.20 / ≤ 0.80, not yet tested on past data)');   // 1.13 was "Put OI heavier" in the ATM table (1.15) …
    expect(pcrBand(1.12).text).toMatch(/^Balanced/);                                    // … and in OI analytics (1.10)
    expect(pcrBand(0.8).text).toMatch(/^Call OI heavier/);
  });

  it('no component carries a second PCR cut-off', () => {
    const files = [];
    const walk = dir => readdirSync(dir).forEach(f => { const p = path.join(dir, f); statSync(p).isDirectory() ? walk(p) : /\.jsx?$/.test(f) && files.push(p); });
    walk(COMPONENTS);
    const offenders = files.filter(f => /pcr[\w.?]*\s*(>=|<=|>|<)\s*\d/i.test(readFileSync(f, 'utf8'))).map(f => path.relative(COMPONENTS, f));
    expect(offenders).toEqual([]);
  });

  it('the OI KPI and the ATM corridor say UNCALIBRATED beside the cut-off', () => {
    // T-3813: the OI block says the ratio in words (more puts / more calls) and draws no cut-off band; the corridor keeps its labelled band
    expect(text(renderToStaticMarkup(<OiSymbolBlock symbol="NIFTY" data={F.OI} loading={false} {...base} />))).not.toMatch(/cut-offs/);
    expect(text(renderToStaticMarkup(<AtmSignalsTable data={F.ATM} loading={false} {...base} />))).toContain('Balanced range (cut-offs ≥ 1.20 / ≤ 0.80, not yet tested on past data)');
  });
});

describe('T-898 M18: the build-up window is named', () => {
  it('uses the service window, else the first-snapshot time, never "previous session"', () => {
    expect(changeWindowText({ change_window: 'since 09:15 today' })).toBe('since 09:15 today');
    expect(changeWindowText({ snapshot_first: '2026-10-07T09:15:30+05:30' })).toBe('since 09:15 (first snapshot of 2026-10-07)');
    expect(changeWindowText({})).toMatch(/^since the first snapshot/);
  });

  it('band, Q2 title, Q2 answer and Q2 / Q4 meta read the same-day window', () => {
    const q1 = text(page('q1'));
    const html = page('q1');
    // T-1402: the band's build-up counts are the Near-price signals card (T-2507), which names the window in its drawer
    const band = text(html.slice(html.indexOf('data-card="signals"'), html.indexOf('</article>', html.indexOf('data-card="signals"'))));
    expect(band).toContain('since 09:15 today');
    expect(band).not.toContain('vs previous session');
    const whole = text(page('q2'));
    const q2 = whole.slice(whole.indexOf('Who is building positions?'), whole.indexOf('What this means'));   // the Q2 card
    for (const part of ['Window 09:15 since 09:15 today', 'Build-up near the money · ATM ±2 · since 09:15 today', 'Δ since 09:15 today']) expect(q2).toContain(part);
    expect(q2).not.toContain('vs previous session');
    expect(text(page('q4'))).toContain('Δ since 09:15 today');
    expect(q1).toContain('vs previous session (06 Oct)');          // Q1: the chain ΔOI really is vs the previous session's close
  });
});

describe('T-898 M6a / M7a / M15: factual OI wording', () => {
  it('no writer, floor, resistance or "in the way" labels on the page or its OI panels', () => {
    const all = ['q1', 'q2', 'q3', 'q4', 'ref'].map(q => text(page(q))).join(' ')
      + text(renderToStaticMarkup(<SmartMoneyBlock symbol="NIFTY" sm={F.SMART_MONEY} oiData={F.OI} loading={false} {...base} />))
      + text(renderToStaticMarkup(<OiSymbolBlock symbol="NIFTY" data={F.OI} loading={false} {...base} />))
      + text(renderToStaticMarkup(<AtmSignalsTable data={F.ATM} loading={false} {...base} />));
    for (const bad of [/[Dd]ominant writer/, /[Ww]riter pressure/, /[Cc]all writers|[Pp]ut writers/, /support floor/i, /[Cc]all resistance/, /support wall/i,
      /in the way/, /PUT OI SHARE HIGHER|CALL OI SHARE HIGHER|BALANCED OI/]) expect(all).not.toMatch(bad);
    for (const good of ['Largest put OI', 'Largest call OI', 'calls 47.2 % · puts 52.8 %', 'Share of open OI']) expect(all).toContain(good);
  });
});

describe('T-898 M25b: no advice verbs, no strategy suggestion', () => {
  it('a rule outcome reads as a pattern', () => {
    expect(patternText({ action: 'BUY_CE', tqs_score: 68 }, '25,000')).toBe('pattern: call-side confluence 68 (not yet tested on past data) · 25,000 CE long build-up');
    expect(patternText({ action: 'SELL_PE', tqs_score: 61 }, '24,900')).toBe('pattern: put-side confluence 61 (not yet tested on past data) · 24,900 PE short build-up');
    // a stale service label with a verb is never shown: the pill uses the pattern name, the cell the service pattern label
    const old = { ...F.ATM, data: [{ ...F.ATM.data[0], strikes_matrix: F.ATM.data[0].strikes_matrix.map(r => ({ ...r, signal: { ...r.signal, action_label: 'BUY CE 25000' } })) }] };
    expect(text(renderToStaticMarkup(<AtmSignalsTable data={old} loading={false} {...base} />))).not.toMatch(ADVICE);
  });

  it('no BUY / SELL verbs, no iron condor, no target / stop / POP on any question, and UNCALIBRATED beside the cut-offs', () => {
    for (const q of ['q1', 'q2', 'q3', 'q4', 'ref']) {
      const t = text(page(q, { drawer: q === 'q4' ? 'matrix' : undefined }));
      expect(t, q).not.toMatch(ADVICE);
      expect(t, q).not.toMatch(/iron condor|Model POP|Target 1|Stop loss|T1:|SL:/i);
    }
    const q4 = text(page('q4'));
    // T-1473: the honesty label is said in plain words on screen (the register value UNCALIBRATED stays in data / tooltips)
    expect(q4).toContain('Cut-offs not yet tested on past data: rule score ≥ 65');
    expect(q4).not.toMatch(/\bUNCALIBRATED\b/);
    expect(q4).toContain('band HIGH ≥ 85, MEDIUM ≥ 70');
    expect(q4).toContain('direction ≥ 60 / ≤ 40');
    expect(q4).toContain('PCR votes ≥ 1.20 / ≤ 0.80');
  });

  it('a stale decision payload with strategy cards still renders none', () => {
    const sig = { ...F.DECISION, seller_strategy: { name: 'Iron condor 24700/24900 PE - 25200/25400 CE', action: 'Sell 24900 PE and 25200 CE; buy 24700 PE', probability_of_profit_pct: 61.4 },
      buyer_strategy: { name: 'Long 25000 CE', action: 'Buy 25000 CE near 120.50', target1: 'Rs 150' } };
    const t = text(renderToStaticMarkup(<SignalBlock symbol="NIFTY" sig={sig} loading={false} {...base} />));
    expect(t).not.toMatch(/Iron condor|Sell 24900|Buy 25000|61\.4|Rs 150/);
  });
});

describe('T-898 M31: IV is a labelled model value', () => {
  it('Q3 says "model IV (spot, no dividend)" with the rate note', () => {
    const html = page('q3');
    expect(MODEL_IV_LABEL).toBe('model IV (spot, no dividend)');
    expect(text(html)).toContain('model IV (spot, no dividend) ⓘ');
    expect(html).toContain(`title="${modelIvNote(F.CHAIN.iv_basis).replace(/'/g, '&#x27;')}"`);
    expect(modelIvNote({ risk_free_rate: 0.052, rate_source: 'config/market_rates.yaml (RBI 91-day T-bill)' }))
      .toBe("Black-Scholes on spot, no dividend, r = 5.20 % (RBI 91-day T-bill). NSE's chain IV uses another rate.");
  });
});
