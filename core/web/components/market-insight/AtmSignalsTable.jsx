'use client';
import { useContext, useState } from 'react';
import s from './MarketInsight.module.css';
import { indexName } from '@/lib/indices';
import { BtnGroup, BuildupPill, DataStateBar, PageSpotContext, pageSpotOf, Panel } from './ui';
import { readMark } from './lib/read-marks';
import EmptyState from '@/components/ui/EmptyState';
import { DASH, enumLabel, isNum, price, strike as fmtStrike } from './lib/format';
import { exactMoney, fixed } from '@/lib/ui-core/money.js';
import { changeWindowText, chipTone, ivBasisLine, ivLabel, modelIvNote, patternName, patternText, pcrBand, pcrWindowLabel, RULE_MATCH, SCORE_NOTE, UNCALIBRATED } from './lib/labels';
import { DataTable } from '@/components/ui';

// Original atm_signals_table.js (LIVE ATM ± 2 SIGNALS & STRIKE MATRIX): index pills, filter modes (strike matrix,
// buy signals only, sell signals only, top picks across the four indices), corridor summary banner, the 7-column
// ATM ± 2 matrix and the top-picks table, each row with CE / PE 5m chart links. Words changed for honesty (T-372):
// "AI top picks" -> top rule matches, "TQS" -> score (uncalibrated) with its band, "Opt confirmed with OTT" -> rule match.
// T-898 (audit M25b): a rule outcome is a PATTERN reading ("CE long build-up pattern"), never "BUY CE" / "SELL PE", and it
// carries no target, stop or credit; the cut-offs (score 65 / 55, band 85 / 70) are shown as UNCALIBRATED.

const ACTION = {
  BUY_CE: { text: patternName('BUY_CE'), tone: 'bull' }, BUY_PE: { text: patternName('BUY_PE'), tone: 'bear' },
  SELL_CE: { text: patternName('SELL_CE'), tone: 'bear' }, SELL_PE: { text: patternName('SELL_PE'), tone: 'bull' }, NEUTRAL: { text: 'NO RULE MATCH', tone: 'neutral' },
};
export const actionLabel = a => ACTION[a] || ACTION.NEUTRAL;

/** T-4052: the card's tabs. Each tab says in one line what it found for the index, never a filter code. */
export const MODES = Object.freeze([['MATRIX', 'Strike matrix (5)'], ['BUYER', 'Long build-up patterns'], ['SELLER', 'Short build-up patterns'], ['TOP', 'Top rule matches']]);
const NONE_WORDS = { MATRIX: 'no strike near the price could be read', BUYER: 'no long build-up pattern near the price right now', SELLER: 'no short build-up pattern near the price right now' };
const FLOW_CLASS = { BUYER: ['LONG_BUILDUP', 'long'], SELLER: ['SHORT_BUILDUP', 'short'] };
/**
 * The line a tab says when it has no rows. T-4191 (live 19 Nov 2026: five puts 'Short buildup' in the matrix while the
 * Short build-up tab said 'none near the price'): a strike's flow class (a position change) is not a rule match (the
 * tab's rows need a score), so the tab says how many strikes DO show that flow in the matrix and why that is not a match.
 */
export function noneLine(mode, symbol, entry = null) {
  const base = `${indexName(symbol)}: ${NONE_WORDS[mode] || NONE_WORDS.MATRIX}.`;
  const [cls, word] = FLOW_CLASS[mode] || [];
  const legs = cls ? (entry?.strikes_matrix || []).flatMap(r => [r.call, r.put]).filter(l => l?.buildup === cls).length : 0;
  return legs ? `${base} The matrix shows ${legs} ${legs === 1 ? 'leg' : 'legs'} with ${word} build-up, which on its own is not a rule match.` : base;
}

export function filterMatrix(rows, mode) {
  const list = Array.isArray(rows) ? rows : [];
  if (mode === 'BUYER') return list.filter(r => r.signal?.role === 'BUYER');
  if (mode === 'SELLER') return list.filter(r => r.signal?.role === 'SELLER');
  return list;
}

export function ottText(side) {
  if (side?.opt_above_ott === true) return `▲ Option above its OTT${isNum(side.opt_distance) ? ` (${exactMoney(side.opt_distance, { sign: true })})` : ''}`;
  if (side?.opt_above_ott === false) return '▼ Option under its OTT';
  return `OTT ${side?.ott_state ? enumLabel(side.ott_state) : 'n/a (not enough option bars)'}`;
}

function Leg({ side, align, leg, ivBasis = null }) {
  return (
    <div style={{ textAlign: align }}>
      <div><strong>{exactMoney(side?.ltp)}</strong> <span className={isNum(side?.pchange) && side.pchange < 0 ? s.bear : s.bull}>{isNum(side?.pchange) ? `${side.pchange >= 0 ? '+' : ''}${side.pchange.toFixed(1)}%` : DASH}</span></div>
      <div>OI: <strong>{side?.oi_formatted || DASH}</strong> <span className={s.muted}>({side?.oi_chg_formatted || DASH})</span></div>
      <div><BuildupPill value={side?.buildup} side={leg} /> <span className={s.tiny}>{ottText(side)}</span></div>
      {side?.reading ? <div className={`${s.tiny} ${s.muted}`}>{side.reading}</div> : null}
      {isNum(side?.iv) ? <div className={`${s.tiny} ${s.muted}`} title={modelIvNote(ivBasis)}>{ivLabel(ivBasis)} {fixed(side.iv, 1)}</div> : null}
    </div>
  );
}

function SignalCell({ sig, strike }) {
  const a = actionLabel(sig?.action);
  const matched = sig?.action && sig.action !== 'NEUTRAL';
  return (
    <div className="wrap">
      <span className="ui-chip" data-tone={chipTone(a.tone)}>{a.text}</span> <span className={s.tiny}>{sig?.label || (matched ? RULE_MATCH : 'No rule match')}</span>
      {matched ? <div className={s.tiny}>{patternText(sig, strike)}</div> : null}
      <div className={`${s.tiny} ${s.muted}`}>{sig?.reason || DASH}</div>
    </div>
  );
}

/** T-4052: a service status such as 'INSUFFICIENT_DATA: needs 28 bars, have 3' in plain words (no code on screen). */
export function barsWords(status, what) {
  if (!status || status === 'OK') return '';
  const m = /needs (\d+) bars?, have (\d+)/.exec(String(status));
  return m ? ` · ${what} not read yet: ${m[2]} of ${m[1]} bars` : ` · ${what} not read yet`;
}

export function CorridorSummary({ entry }) {
  const pageSpot = useContext(PageSpotContext);   // T-4191: the page's one spot
  const spot = pageSpotOf(pageSpot, entry?.symbol, entry?.spot_price);
  const c = entry?.atm_corridor_summary || {};
  const t = entry?.technical_indicators || {};
  // T-4191 (live 19 Nov 2026: 'OTT Bearish' with the index above its OTT line): the OTT state is read from the recorded
  // bars; when the index price now sits on the other side of the line, the card says so instead of two opposite words
  const side = isNum(t.ott_value) && isNum(spot) ? (spot > t.ott_value ? 'above' : 'under') : null;
  const disagrees = (side === 'above' && /BEAR/i.test(String(t.ott_state))) || (side === 'under' && /BULL/i.test(String(t.ott_state)));
  const windows = entry?.pcr_by_window || null;
  return (
    <div className={s.stats}>
      <div className={s.stat}><span className={s.statLabel}>{entry?.symbol ? indexName(entry.symbol) : 'Index'} spot &amp; ATM</span>
        <span className={s.statValue}>{price(spot, 1)}</span><span className={s.statSub}>(ATM: {fmtStrike(entry?.atm_strike)}) · lot {entry?.lot_size ?? DASH}</span></div>
      <div className={s.stat}><span className={s.statLabel}>ATM ± 2 corridor total OI</span>
        <span className={s.statValue}>{c.total_corridor_oi_formatted || DASH}</span>
        <span className={s.statSub}>({c.total_call_oi_chg_formatted || DASH} CE : {c.total_put_oi_chg_formatted || DASH} PE change)</span></div>
      <div className={s.stat}><span className={s.statLabel}>Difference in OI (PE - CE)</span>
        <span className={s.statValue}>{c.corridor_oi_diff_formatted || DASH}</span>
        <span className={s.statSub}>ΔOI diff: {c.corridor_oi_chg_diff_formatted || DASH}</span></div>
      <div className={s.stat}><span className={s.statLabel}>Corridor PCR · {pcrWindowLabel(c.corridor_pcr_window ? c.corridor_pcr_window.replace(' strikes', '') : null)}</span>
        <span className={s.statValue}>{fixed(c.corridor_pcr, 2)}</span>
        <span className={s.statSub}>{isNum(c.corridor_pcr) ? pcrBand(c.corridor_pcr).text : DASH}</span></div>
      <div className={s.stat}><span className={s.statLabel}>Spot OTT &amp; ADX</span>
        <span className={s.statValue}>OTT {enumLabel(t.ott_state)}{isNum(t.ott_value) ? ` · ${fixed(t.ott_value, 2)}` : ''}</span>
        <span className={s.statSub}>ADX {fixed(t.adx, 1)} {t.velocity ? `(${enumLabel(t.velocity)})` : ''}{barsWords(t.adx_status, 'ADX')}{barsWords(t.ott_status, 'OTT')}{disagrees ? ` · the OTT state is read from the recorded bars; the index is now ${side} its OTT line` : ''}</span></div>
      {windows ? <div className={s.stat}><span className={s.statLabel}>PCR by window (OI / volume)</span>
        <span className={s.statSub}>{Object.entries(windows).map(([k, w]) => `${pcrWindowLabel(k)}: ${fixed(w?.oi, 2)} / ${fixed(w?.volume, 2)}`).join(' · ')}</span></div> : null}
    </div>
  );
}

// owner 16 Nov 2026 (Option chain item 9): the matrix and the top matches are the shared DataTable (stacked on a phone,
// no box of its own: the rows grow the card), the ATM row marked by its tag chip, numbers right-aligned in tabular figures.
const matrixColumns = (entry, onOpenChart, ivBasis = null) => [
  { key: 'strike', header: 'Strike', render: r => <><strong className={s.num}>{fmtStrike(r.strike)}</strong> <span className="ui-chip" data-tone={r.step_tag === 'ATM' ? 'act' : undefined} data-atm={r.step_tag === 'ATM' ? 'true' : undefined}>{r.step_tag}</span>
    <div className={s.tiny}>{isNum(r.dist_from_spot) ? `${r.dist_from_spot > 0 ? '+' : ''}${r.dist_from_spot}` : DASH} pts from spot</div></>, sortValue: r => r.strike },
  { key: 'call', header: 'Calls (CE): contract and OI', render: r => <Leg side={r.call} leg="CE" align="left" ivBasis={ivBasis} /> },
  { key: 'diff', header: 'OI difference and PCR', align: 'end', render: r => <span className={s.num}><div>{r.oi_diff_formatted || DASH}</div><div>OI change <strong>{r.oi_chg_diff_formatted || DASH}</strong></div>
    <div>Strike PCR <strong>{fixed(r.strike_pcr, 2)}</strong></div></span> },
  { key: 'put', header: 'Puts (PE): contract and OI', render: r => <Leg side={r.put} leg="PE" align="left" ivBasis={ivBasis} /> },
  { key: 'pattern', header: 'Pattern (rule match)', render: r => <SignalCell sig={r.signal} strike={fmtStrike(r.strike)} /> },
  { key: 'score', header: `Score of 100 (${UNCALIBRATED})`, label: 'Score', align: 'end', sortValue: r => r.signal?.tqs_score ?? null,
    render: r => <span className={s.num} title={r.signal?.score_note || SCORE_NOTE}>{fixed(r.signal?.tqs_score, 0)}<div className={s.tiny}>band {r.signal?.score_band || r.signal?.conviction || DASH}</div></span> },
  { key: 'chart', header: '5 min chart', render: r => <><button type="button" className={s.btn} aria-label={`Open ${entry.symbol} ${fmtStrike(r.strike)} call chart`} onClick={() => onOpenChart && onOpenChart(entry.symbol, r.strike, 'CE')}>CE 5m</button>{' '}
    <button type="button" className={s.btn} aria-label={`Open ${entry.symbol} ${fmtStrike(r.strike)} put chart`} onClick={() => onOpenChart && onOpenChart(entry.symbol, r.strike, 'PE')}>PE 5m</button></> },
];

export function MatrixTable({ entry, mode, onOpenChart, compact = false, ivBasis = null }) {
  const rows = filterMatrix(entry?.strikes_matrix, mode);
  return (
    <div data-table-scroll="" className={compact ? s.compactWrap : undefined}>
      <DataTable label={`${entry?.symbol || 'Index'} strike matrix`} columns={matrixColumns(entry || {}, onOpenChart, ivBasis)} rows={rows} rowKey={r => String(r.strike)}
        face={compact ? ['strike', 'call', 'diff', 'put', 'score'] : undefined}
        empty={<p className="ui-state" data-testid="atm-none">{noneLine(mode, entry?.symbol, entry)}</p>} />
      {entry?.excluded_strikes?.length ? <p className={s.caveat}>Left out: {entry.excluded_strikes.map(x => `${fmtStrike(x.strike)} (${x.reason})`).join('; ')}</p> : null}
    </div>
  );
}

const topColumns = (onOpenChart, pageSpot) => [
  { key: 'index', header: 'Index and spot', render: ({ e, isTop }) => <><strong>{indexName(e.symbol)}</strong> {isTop ? <span className="ui-chip" data-tone="act" title={e.top_recommendation?.label}>Highest-scoring rule match</span> : null}
    <div className={`${s.tiny} ${s.num}`}>Spot {price(pageSpotOf(pageSpot, e.symbol, e.spot_price), 1)} · ATM {fmtStrike(e.atm_strike)}</div></> },
  { key: 'trend', header: 'OTT trend', render: ({ e }) => <>OTT {enumLabel(e.technical_indicators?.ott_state)}<div className={s.tiny}>ADX {fixed(e.technical_indicators?.adx, 1)}</div></> },
  { key: 'pattern', header: 'Pattern', render: ({ role }) => (role === 'BUYER' ? 'Long build-up pattern' : 'Short build-up pattern') },
  { key: 'strike', header: 'Top strike (ATM ± 2)', render: ({ e, t }) => <><strong className={s.num}>{t.strike_label || fmtStrike(t.strike)}</strong>
    <div className={`${s.tiny} ${s.num}`}>OI {t.oi_formatted || DASH} ({t.oi_chg_formatted || DASH})</div>
    <div className={s.tiny}>{topOttWords(e, t)} · {RULE_MATCH}</div></> },
  { key: 'ltp', header: 'Last price (₹)', label: 'Last price', align: 'end', render: ({ t }) => <span className={s.num}>{exactMoney(t.ltp)}</span>, sortValue: ({ t }) => t.ltp },
  { key: 'score', header: `Score of 100 (${UNCALIBRATED})`, label: 'Score', align: 'end', render: ({ t }) => <span className={s.num}>{fixed(t.tqs_score, 0)}</span>, sortValue: ({ t }) => t.tqs_score },
  { key: 'chart', header: '5 min chart', render: ({ e, t, role }) => <><button type="button" className={s.btn} aria-label={`Open ${e.symbol} ${fmtStrike(t.strike)} ${(t.option_type || (role === 'BUYER' ? 'CE' : 'PE')) === 'CE' ? 'call' : 'put'} chart`} onClick={() => onOpenChart && onOpenChart(e.symbol, t.strike, t.option_type || (role === 'BUYER' ? 'CE' : 'PE'))}>View 5m chart</button></> },
];

/** T-4052 (owner 17 Nov 2026: 'Option not above its OTT · Option price above its OTT line' in one line): the top match's
 *  OTT in ONE statement, from the option leg the matrix row carries (above, under, or not read for want of bars); the
 *  served `rule_match` text was a fixed label that always said 'above', so it is not shown. */
export function topOttWords(e, t) {
  const row = (e?.strikes_matrix || []).find(r => r.strike === t?.strike);
  const leg = row ? row[(t?.option_type || '') === 'PE' ? 'put' : 'call'] : null;
  const above = leg ? leg.opt_above_ott : t && 'option_above_ott' in t ? t.option_above_ott : t?.option_ott_confirmed === true ? true : null;
  if (above === true) return 'Option above its OTT';
  if (above === false) return 'Option under its OTT';
  return 'Option OTT not read (not enough option bars)';
}

export function TopPicksTable({ entries, onOpenChart }) {
  const pageSpot = useContext(PageSpotContext);
  const rows = [];
  (entries || []).forEach(e => {
    const top = e.top_recommendation || {};
    if (e.best_buyer_trade) rows.push({ e, t: e.best_buyer_trade, role: 'BUYER', isTop: top.role === 'BUYER' });
    if (e.best_seller_trade) rows.push({ e, t: e.best_seller_trade, role: 'SELLER', isTop: top.role === 'SELLER' });
  });
  return <DataTable label="Top rule matches" columns={topColumns(onOpenChart, pageSpot)} rows={rows} rowKey={r => `${r.e.symbol}-${r.role}`}
    empty={<p className="ui-state" data-testid="atm-none">No index has a long or short build-up pattern right now.</p>} />;
}

/** T-3979: the one quiet line for an index this read does not cover (no other index's numbers in its place). */
export const notRecordedLine = symbol => `ATM ± 2 signals are not recorded for ${indexName(symbol)}.`;

/**
 * T-4052 (owner 17 Nov 2026: of the tabs 'one ... click loads data and works, missing indices'): the card shows the
 * PAGE's index (the page picks the index once; the card had a picker of its own offering the four indices this read
 * covers), and every tab answers for it: its rows, or one line saying there are none (never a filter code), or, for an
 * index this read does not cover, that it is not recorded. Top rule matches lists every covered index and names the
 * page's recorded indices it does not cover. The tab choice stays when the index changes.
 * `indices`: the page's index list (lib/index-list), null while unread.
 */
export default function AtmSignalsTable({ data, error, loading, session, now, onOpenChart, symbol = 'NIFTY', indices = null, compact = false, ivBasis = null }) {
  const [mode, setMode] = useState('MATRIX');
  const entries = Array.isArray(data?.data) ? data.data : [];
  const entry = entries.find(e => e.symbol === symbol) || null;
  const missing = entries.length && !entry ? notRecordedLine(symbol) : '';
  const pageIndices = (indices || []).filter(i => i.recorded).map(i => i.symbol);
  const uncovered = entries.length ? pageIndices.filter(x => !entries.some(e => e.symbol === x)) : [];
  // T-4052 (live 19 Nov 2026: 'Top rule matches (4 indices)' on a page of 7 recorded indices): the tab says how many of
  // the page's recorded indices this read covers ('4 of 7 indices'); the tab itself names the ones it does not
  const covered = uncovered.length ? `${pageIndices.length - uncovered.length} of ${pageIndices.length}` : String(entries.length);
  return (
    <Panel title="Live ATM ± 2 signals & strike matrix"
      actions={<span className="ui-chip" data-tone={chipTone(data?.status === 'OK' ? 'live' : 'watch')}>{entries.length ? `${indexName(symbol)} · ${entry ? 'read' : 'not recorded'}` : 'no data'}</span>}>
      <p className={`${s.small} ${s.muted}`}>ATM ± 2 strikes (ATM-2 … ATM+2) | total OI, ΔOI {entry ? changeWindowText(entry) : 'since the first snapshot of the session'}, strike PCR, net OI difference and the trend-line (OTT) rule check. {RULE_MATCH}; scores and cut-offs ({entry?.cutoffs ? `score ${entry.cutoffs.rule_score_min} / ${entry.cutoffs.short_buildup_score_min}, band ${entry.cutoffs.band_high_at_least} / ${entry.cutoffs.band_medium_at_least}` : 'score 65 / 55, band 85 / 70'}) are {UNCALIBRATED}. Patterns are readings, never orders.</p>
      <div className={s.headerGroup}>
        <BtnGroup label="ATM signals view" value={mode} onChange={setMode} options={MODES.map(([v, t]) => [v, v === 'TOP' && entries.length ? `${t} (${covered} indices)` : t])} />
      </div>
      <DataStateBar data={data} error={error} loading={loading} session={session} now={now} />
      {!entries.length ? <EmptyState state="waiting" what="the ATM ± 2 option chain and OTT indicators" />
        : mode === 'TOP' ? <>
          <TopPicksTable entries={entries} onOpenChart={onOpenChart} />
          {uncovered.length ? <p className="ui-state" data-testid="atm-uncovered">Not recorded by this read: {uncovered.map(x => indexName(x)).join(', ')}.</p> : null}
        </>
          : missing ? <p className="ui-state" data-testid="atm-not-recorded">{missing}</p> : <>
            {entry?.status === 'INSUFFICIENT_DATA' ? <p className={s.watch}>{indexName(entry.symbol)}: not enough data yet{entry.reason ? ` (${entry.reason})` : ''}.</p> : null}
            {readMark(entry) ? <p className={s.watch} data-testid="atm-mark">{readMark(entry).label}{readMark(entry).reason ? `: ${readMark(entry).reason}` : ''}. No rule match is stated while this is so.</p> : null}
            <CorridorSummary entry={entry} />
            {ivBasis ? <p className={`${s.tiny} ${s.muted}`} data-testid="iv-basis">{ivLabel(ivBasis)}: {ivBasisLine(ivBasis)}</p> : null}
            <MatrixTable entry={entry} mode={mode} onOpenChart={onOpenChart} compact={compact} ivBasis={ivBasis} />
          </>}
    </Panel>
  );
}
