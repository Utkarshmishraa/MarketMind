// T-3721 (Research > Coverage): the words of GET /api/ideas/coverage-matrix. Behaviour and words, not pixels; SIMULATED counts. Fails on the old
// code: there was no Coverage tab, read or model.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {coverageCards} from '../components/research/CoverageTab';
import {calibrationLines, matrixRows, plain, sampleLine} from '../components/research/coverage-model';
import {screenGuardHits} from '../lib/plain-words';

const text = markup => markup.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&quot;|&amp;/g, ' ');
const html = cards => cards.map(c => renderToStaticMarkup(<>{c.body}{c.footer}</>)).join(' ');
const cell = (state, alerts = 0, days = 0, families = {}) => ({state, alerts, sessions_with_alert: days, families});
const BODY = {state: 'OK', label: 'RESEARCH / READ-ONLY: counted from recorded live sessions and alerts', recorded_sessions: 32, first_recorded_session: '2026-10-05',
  min_sessions: 5, conditions: ['range_day', 'down_trend_day'], kinds: ['index_option_calls', 'stocks'], history_sessions: {range_day: 700, down_trend_day: 90},
  basis: "Idea kinds as the live ideas store recorded them; conditions are NIFTY 50's own day.",
  matrix: {range_day: {sessions: 20, index_option_calls: cell('COVERED', 9, 7, {A: 9}), stocks: cell('GAP')},
           down_trend_day: {sessions: 0, index_option_calls: cell('NOT SEEN'), stocks: cell('NOT SEEN')}},
  calibratable: {cells: {'range_day | stocks': {state: 'GAP', now: true, why: '700 history sessions with range_day; the stock\'s own bars (equity layer)'},
                         'down_trend_day | stocks': {state: 'NOT SEEN', now: false, why: 'only 90 history sessions with down_trend_day (needs 100)'}},
                 calibratable_now: ['range_day | stocks'], blocked: ['down_trend_day | stocks']}};

describe('Research > Coverage words', () => {
  it('draws each condition with its sessions and each cell as a state in words with its alert count and sessions', () => {
    const rows = matrixRows(BODY);
    expect(rows.map(r => [r.label, r.sessions])).toEqual([['Range days', 20], ['Down-trend days', 0]]);
    expect(rows[0].cells.index_option_calls).toMatchObject({words: 'Covered', alerts: 9, days: 7});
    expect(rows[0].cells.stocks).toMatchObject({words: 'No alert', alerts: 0});
    expect(rows[1].cells.stocks.words).toBe('Not seen yet');                           // a condition that never happened is unknown, not a gap
    const shown = text(html(coverageCards(BODY)));
    expect(shown).toContain('9 on 7 sessions');
    expect(shown).toContain('Research, read-only: counted from recorded live sessions and alerts');   // the label, in plain words
    expect(shown).toContain('32 recorded sessions since Mon 5 Oct');                  // a date in words, never 2026-10-05
    expect(screenGuardHits(shown)).toEqual([]);                                         // no internal code on screen
  });

  it('says every reason with the condition and kind in words and lists what could be tested now apart from what cannot', () => {
    expect(plain('700 history sessions with range_day; index_option_calls')).toBe('700 history sessions with range days; index calls');
    const lines = calibrationLines(BODY);
    expect(lines.now).toEqual(["Range days · Stocks: 700 history sessions with range days; the stock's own bars (equity layer)"]);
    expect(lines.blocked[0]).toContain('only 90 history sessions with down-trend days (needs 100)');
  });

  it('warns that a thin record makes every gap unknown, and an empty or failed read says which job fills it', () => {
    expect(sampleLine({...BODY, recorded_sessions: 3})).toContain('fewer than 5: read every gap as unknown');
    expect(sampleLine({recorded_sessions: 0})).toBe('No recorded session yet.');
    const empty = coverageCards({state: 'EMPTY', reason: 'No coverage matrix is stored yet: its job has not run on this machine.',
      job: {job: 'coverage', name: 'Coverage job', last_session: null}, fills: 'The coverage job counts, after each close.'});
    expect(empty.map(c => c.id)).toEqual(['coverage-empty']);
    expect(text(html(empty))).toContain('Coverage job: The coverage job counts');
    expect(coverageCards(null)[0].id).toBe('coverage-empty');
  });
});
