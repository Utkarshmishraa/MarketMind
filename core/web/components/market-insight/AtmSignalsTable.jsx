'use client';
import { useState } from 'react';
import s from './MarketInsight.module.css';
import { BtnGroup, BuildupPill, DataStateBar, Panel } from './ui';
import EmptyState from '@/components/ui/EmptyState';
import { DASH, enumLabel, isNum, price, strike as fmtStrike } from './lib/format';
import { exactMoney, fixed } from '@/lib/ui-core/money.js';
import { changeWindowText, chipTone, MODEL_IV_LABEL, modelIvNote, patternName, patternText, pcrBand, pcrWindowLabel, RULE_MATCH, SCORE_NOTE, SYMBOLS, UNCALIBRATED } from './lib/labels';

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

function Leg({ side, align, leg }) {
  return (
    <div style={{ textAlign: align }}>
      <div><strong>{exactMoney(side?.ltp)}</strong> <span className={isNum(side?.pchange) && side.pchange < 0 ? s.bear : s.bull}>{isNum(side?.pchange) ? `${side.pchange >= 0 ? '+' : ''}${side.pchange.toFixed(1)}%` : DASH}</span></div>
      <div>OI: <strong>{side?.oi_formatted || DASH}</strong> <span className={s.muted}>({side?.oi_chg_formatted || DASH})</span></div>
      <div><BuildupPill value={side?.buildup} side={leg} /> <span className={s.tiny}>{ottText(side)}</span></div>
      {side?.reading ? <div className={`${s.tiny} ${s.muted}`}>{side.reading}</div> : null}
      {isNum(side?.iv) ? <div className={`${s.tiny} ${s.muted}`} title={modelIvNote()}>{MODEL_IV_LABEL} {fixed(side.iv, 1)}</div> : null}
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

export function CorridorSummary({ entry }) {
  const c = entry?.atm_corridor_summary || {};
  const t = entry?.technical_indicators || {};
  const windows = entry?.pcr_by_window || null;
  return (
    <div className={s.stats}>
      <div className={s.stat}><span className={s.statLabel}>{entry?.symbol} spot &amp; ATM</span>
        <span className={s.statValue}>{price(entry?.spot_price, 1)}</span><span className={s.statSub}>(ATM: {fmtStrike(entry?.atm_strike)}) · lot {entry?.lot_size ?? DASH}</span></div>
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
        <span className={s.statSub}>ADX {fixed(t.adx, 1)} {t.velocity ? `(${enumLabel(t.velocity)})` : ''}{t.adx_status && t.adx_status !== 'OK' ? ` · ${t.adx_status}` : ''}{t.ott_status && t.ott_status !== 'OK' ? ` · ${t.ott_status}` : ''}</span></div>
      {windows ? <div className={s.stat}><span className={s.statLabel}>PCR by window (OI / volume)</span>
        <span className={s.statSub}>{Object.entries(windows).map(([k, w]) => `${pcrWindowLabel(k)}: ${fixed(w?.oi, 2)} / ${fixed(w?.volume, 2)}`).join(' · ')}</span></div> : null}
    </div>
  );
}

export function MatrixTable({ entry, mode, onOpenChart, compact = false }) {
  const rows = filterMatrix(entry?.strikes_matrix, mode);
  return (
    <div data-table-scroll="" className={`${s.tableWrap} ${compact ? s.compactWrap : ''}`}>
      <table className={`${s.table} ${compact ? s.compactTable : ''}`}>
        <thead><tr>
          <th className="left">Strike / tag</th><th className="left">Call (CE) contract &amp; OI</th><th className="center">OI difference &amp; PCR</th>
          <th className="left">Put (PE) contract &amp; OI</th><th className="left">Pattern (rule match)</th><th title={SCORE_NOTE}>Score ({UNCALIBRATED})</th><th>5m chart</th>
        </tr></thead>
        <tbody>
          {rows.length ? rows.map(r => (
            <tr key={r.strike} className={r.step_tag === 'ATM' ? s.atmRow : undefined}>
              <td className="left"><strong>{fmtStrike(r.strike)}</strong> <span className="ui-chip">{r.step_tag}</span>
                <div className={s.tiny}>{isNum(r.dist_from_spot) ? `${r.dist_from_spot > 0 ? '+' : ''}${r.dist_from_spot}` : DASH} pts from spot</div></td>
              <td className="left"><Leg side={r.call} leg="CE" align="left" /></td>
              <td className="center"><div>{r.oi_diff_formatted || DASH}</div><div>ΔOI: <strong>{r.oi_chg_diff_formatted || DASH}</strong></div>
                <div>Strike PCR: <strong>{fixed(r.strike_pcr, 2)}</strong></div></td>
              <td className="left"><Leg side={r.put} leg="PE" align="left" /></td>
              <td className="wrap"><SignalCell sig={r.signal} strike={fmtStrike(r.strike)} /></td>
              <td title={r.signal?.score_note || SCORE_NOTE}><div>{fixed(r.signal?.tqs_score, 0)} <span className={s.muted}>/100</span></div>
                <div className={s.tiny}>band {r.signal?.score_band || r.signal?.conviction || DASH} ({UNCALIBRATED})</div></td>
              <td><button type="button" className={s.btn} aria-label={`Open ${entry.symbol} ${fmtStrike(r.strike)} call chart`} onClick={() => onOpenChart && onOpenChart(entry.symbol, r.strike, 'CE')}>CE 5m</button>{' '}
                <button type="button" className={s.btn} aria-label={`Open ${entry.symbol} ${fmtStrike(r.strike)} put chart`} onClick={() => onOpenChart && onOpenChart(entry.symbol, r.strike, 'PE')}>PE 5m</button></td>
            </tr>
          )) : <tr><td colSpan={7} className="center">No strikes matched filter mode &quot;{mode}&quot; for {entry?.symbol || 'this index'}.</td></tr>}
        </tbody>
      </table>
      {entry?.excluded_strikes?.length ? <p className={s.caveat}>Left out: {entry.excluded_strikes.map(x => `${fmtStrike(x.strike)} (${x.reason})`).join('; ')}</p> : null}
    </div>
  );
}

export function TopPicksTable({ entries, onOpenChart }) {
  const rows = [];
  (entries || []).forEach(e => {
    const top = e.top_recommendation || {};
    if (e.best_buyer_trade) rows.push({ e, t: e.best_buyer_trade, role: 'BUYER', isTop: top.role === 'BUYER' });
    if (e.best_seller_trade) rows.push({ e, t: e.best_seller_trade, role: 'SELLER', isTop: top.role === 'SELLER' });
  });
  return (
    <div className={s.tableWrap}>
      <table className={s.table}>
        <thead><tr><th className="left">Index / spot</th><th className="left">OTT trend</th><th className="left">Pattern</th><th className="left">Top strike (ATM ± 2)</th>
          <th>LTP</th><th title={SCORE_NOTE}>Score ({UNCALIBRATED})</th><th className="left">Bot status · chart</th></tr></thead>
        <tbody>
          {rows.length ? rows.map(({ e, t, role, isTop }) => (
            <tr key={`${e.symbol}-${role}`}>
              <td className="left"><strong>{e.symbol}</strong> {isTop ? <span className="ui-chip" data-tone="act" title={e.top_recommendation?.label}>★ Highest-scoring rule match</span> : null}
                <div className={s.tiny}>Spot {price(e.spot_price, 1)} | ATM {fmtStrike(e.atm_strike)}</div></td>
              <td className="left">OTT {enumLabel(e.technical_indicators?.ott_state)}<div className={s.tiny}>ADX {fixed(e.technical_indicators?.adx, 1)}</div></td>
              <td className="left">{role === 'BUYER' ? 'Long build-up pattern' : 'Short build-up pattern'}</td>
              <td className="left"><strong>{t.strike_label || fmtStrike(t.strike)}</strong>
                <div className={s.tiny}>OI {t.oi_formatted || DASH} ({t.oi_chg_formatted || DASH})</div>
                <div className={s.tiny}>{t.option_ott_confirmed ? '▲ Option above its OTT' : '▼ Option not above its OTT'} · {t.rule_match || RULE_MATCH}</div></td>
              <td>{exactMoney(t.ltp)}</td>
              <td>{fixed(t.tqs_score, 0)} <span className={s.muted}>/100</span></td>
              <td className="left"><div className={s.tiny}>{e.bot_status || DASH}</div>
                <button type="button" className={s.btn} aria-label={`Open ${e.symbol} ${fmtStrike(t.strike)} ${(t.option_type || (role === 'BUYER' ? 'CE' : 'PE')) === 'CE' ? 'call' : 'put'} chart`} onClick={() => onOpenChart && onOpenChart(e.symbol, t.strike, t.option_type || (role === 'BUYER' ? 'CE' : 'PE'))}>View 5m chart</button></td>
            </tr>
          )) : <tr><td colSpan={7} className="center">No index has a long or short build-up pattern right now.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

export default function AtmSignalsTable({ data, error, loading, session, now, onOpenChart, initialSymbol = 'NIFTY', compact = false }) {
  const [mode, setMode] = useState('MATRIX');
  const [symbol, setSymbol] = useState(initialSymbol);
  const entries = Array.isArray(data?.data) ? data.data : [];
  const entry = entries.find(e => e.symbol === symbol) || entries[0];
  return (
    <Panel title="Live ATM ± 2 signals & strike matrix"
      actions={<span className="ui-chip" data-tone={chipTone(data?.status === 'OK' ? 'live' : 'watch')}>{entries.length ? `${entries.length} indices · ${data?.status || 'status n/a'}` : 'no data'}</span>}>
      <p className={`${s.small} ${s.muted}`}>ATM ± 2 strikes (ATM-2 … ATM+2) | total OI, ΔOI {entry ? changeWindowText(entry) : 'since the first snapshot of the session'}, strike PCR, net OI difference and the OTT rule engine. {RULE_MATCH}; scores and cut-offs ({entry?.cutoffs ? `score ${entry.cutoffs.rule_score_min} / ${entry.cutoffs.short_buildup_score_min}, band ${entry.cutoffs.band_high_at_least} / ${entry.cutoffs.band_medium_at_least}` : 'score 65 / 55, band 85 / 70'}) are {UNCALIBRATED}. Patterns are readings, never orders.</p>
      <div className={s.headerGroup}>
        <span className={s.tiny}>INDEX:</span>
        <BtnGroup label="ATM signals index" value={symbol} onChange={setSymbol} options={SYMBOLS.map(x => [x, x])} />
        <BtnGroup label="ATM signals filter" value={mode} onChange={setMode}
          options={[['MATRIX', 'Strike matrix (5)'], ['BUYER', 'Long build-up patterns'], ['SELLER', 'Short build-up patterns'], ['TOP', 'Top rule matches (4 indices)']]} />
      </div>
      <DataStateBar data={data} error={error} loading={loading} session={session} now={now} />
      {!entries.length ? <EmptyState state="waiting" what="the ATM ± 2 option chain and OTT indicators" />
        : mode === 'TOP' ? <TopPicksTable entries={entries} onOpenChart={onOpenChart} />
          : <>
            {entry?.status === 'INSUFFICIENT_DATA' ? <p className={s.watch}>{entry.symbol}: INSUFFICIENT DATA — {entry.reason}</p> : null}
            <CorridorSummary entry={entry} />
            <MatrixTable entry={entry} mode={mode} onOpenChart={onOpenChart} compact={compact} />
          </>}
    </Panel>
  );
}
