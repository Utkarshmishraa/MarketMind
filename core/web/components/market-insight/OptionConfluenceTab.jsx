'use client';
import { useState } from 'react';
import s from './MarketInsight.module.css';
import { INSIGHT_QUERIES, useInsight } from '@/hooks/useMarketInsight';
import { BtnGroup, DataStateBar, Panel, Pill } from './ui';
import EmptyState from '@/components/ui/EmptyState';
import { DASH, enumLabel, isNum, price, strike as fmtStrike } from './lib/format';
import { fixed } from '@/lib/ui-core/money.js';
import { SCORE_NOTE, SYMBOLS, buildupLabel, modelIvNote } from './lib/labels';
import { plainCode } from '@/lib/plain-words';
import { istDateWeekday } from '@/lib/ist-format';   // WP-1: the shared day format (X9) once it lands

// Original option_confluence.js (OPTION CONFLUENCE ANALYSIS ATM ± 2): index, corridor (± 2 / 3 / 5), signal filter
// (all / bullish / bearish / high score), the summary panel and the 23-column table (sticky strike; CE 6 columns;
// corridor flow 2; PE 6; four price-confirmation indicators; score, bias, signal; 5m chart). The original's indicator
// names Shonya / Proximity are the service's MaxPainGravity / CorridorPosition and are shown under both names.

export function filterConfluence(rows, filter) {
  const list = Array.isArray(rows) ? rows : [];
  if (filter === 'BULLISH') return list.filter(r => String(r.confluence?.final_bias || '').includes('BULLISH'));
  if (filter === 'BEARISH') return list.filter(r => String(r.confluence?.final_bias || '').includes('BEARISH'));
  if (filter === 'HIGH_SCORE') return list.filter(r => isNum(r.confluence?.score) && (r.confluence.score >= 65 || r.confluence.score <= 35));
  return list;
}

const biasTone = b => (String(b || '').includes('BULLISH') ? 'bull' : String(b || '').includes('BEARISH') ? 'bear' : 'neutral');

/**
 * UI WP-2 (spec OC3 + OC5, owner review 16 Nov: "Corridor PCR", "Shonya / MaxPainGravity", "TrendStr" on screen, and
 * five tiles leaving a hole): the summary as six tiles in a two-column grid of equal rows, in plain words. The service's
 * own indicator names (CorridorPosition, MaxPainGravity, the original's Shonya / Proximity) are each tile's tooltip.
 */
export function ConfluenceSummary({ data }) {
  const sm = data?.summary || {};
  const i1 = sm.indicator_1 || {}, i2 = sm.indicator_2 || {}, i3 = sm.indicator_3 || {}, i4 = sm.indicator_4 || {};
  const near = `${data?.range ?? DASH} strikes each side`;
  const expiry = data?.expiry ? istDateWeekday(data.expiry) || data.expiry : '';
  return (
    <div className={`${s.stats} ${s.stats2}`} data-testid="confluence-summary">
      <div className={s.stat}><span className={s.statLabel}>{data?.symbol} price</span>
        <span className={s.statValue}>₹{price(data?.spot_price, 1)}</span>
        <span className={s.statSub}>Strike at the price {fmtStrike(data?.atm_strike)} · step {data?.strike_step ?? DASH} pts{expiry ? ` · expiry ${expiry}` : ''}</span></div>
      <div className={s.stat} title={`Confluence score of the corridor (ATM ± ${data?.range ?? DASH}); untested weights`}><span className={s.statLabel}>Lean near the price</span>
        <span className={s.statValue}><Pill tone={biasTone(sm.overall_bias)}>{enumLabel(sm.overall_bias)}</Pill> {fixed(sm.confluence_score, 1)} <span className={s.muted}>/100</span></span>
        <span className={s.statSub} title={`Corridor PCR (ATM ± ${data?.range ?? DASH} strikes)`}>Puts vs calls, near the price ({near}): <strong>{fixed(sm.corridor_pcr, 2)}</strong></span>
        <span className={s.statSub}>Change in open puts minus calls: <strong>{sm.corridor_oi_chg_diff_formatted || DASH}</strong></span></div>
      <div className={s.stat}><span className={s.statLabel}>Most open positions</span>
        <span className={s.statSub}>Puts: <strong>{fmtStrike(sm.strong_support)}</strong></span>
        <span className={s.statSub}>Calls: <strong>{fmtStrike(sm.strong_resistance)}</strong></span></div>
      <div className={s.stat}><span className={s.statLabel}>Call and put flow</span>
        <span className={s.statSub}>Calls: {sm.ce_positioning || DASH}</span>
        <span className={s.statSub}>Puts: {sm.pe_positioning || DASH}</span></div>
      <div className={s.stat}><span className={s.statLabel}>Trend</span>
        <span className={s.statSub}>Trend line: {enumLabel(i1.state)}{i1.position ? ` (${String(i1.position).toLowerCase()}${isNum(i1.value) ? ` ${fixed(i1.value, 1)}` : ''})` : ''}</span>
        <span className={s.statSub} title={i2.name || 'TrendDir'}>Trend strength: {isNum(i2.strength) ? `${i2.strength > 0 ? '+' : ''}${i2.strength.toFixed(2)}` : enumLabel(i2.state)}</span></div>
      <div className={s.stat}><span className={s.statLabel}>Max pain and the walls</span>
        <span className={s.statSub} title={`Shonya / ${i3.name || 'MaxPainGravity'}`}>Price against max pain: <strong>{enumLabel(i3.state)}</strong></span>
        <span className={s.statSub} title={`Proximity / ${i4.name || 'CorridorPosition'}`}>Between the largest put and call strikes: <strong>{isNum(i4.per) ? `${i4.per.toFixed(0)}%` : DASH}</strong></span></div>
    </div>
  );
}

/**
 * T-3669: one strike leg's flow and view, short for the cell and in full for its tooltip and the row detail. The flow
 * is the backend build-up class as a chip ("Short buildup"); the view is the option's own trend reading in two words
 * ("Bullish above": the option price above its trailing trend line). The full sentence (the service's interpretation
 * plus the trend reading) never sits in the cell, so each strike row stays one line high.
 */
export function legFlowView(leg, side) {
  const b = buildupLabel(leg?.buildup, side);
  const state = leg?.trend?.alphatrend, pos = leg?.trend?.position ? String(leg.trend.position).toLowerCase() : '';
  const view = state ? [enumLabel(state), pos].filter(Boolean).join(' ') : '';
  const trend = state ? `Option trend ${enumLabel(state)}${pos ? `, price ${pos} its trend line` : ''}` : '';
  const sentence = [leg?.interpretation, trend].filter(Boolean).join('. ') || 'No class: zero change or below the materiality threshold';
  return { chip: b.name, tone: b.tone, view, sentence };
}

function LegCells({ leg, side }) {
  const fv = legFlowView(leg, side);
  return (
    <>
      <td>{leg?.oi_formatted || DASH}</td>
      <td>{leg?.oi_chg_formatted || DASH}</td>
      <td>₹{fixed(leg?.ltp, 1)} <span className={isNum(leg?.pchange) && leg.pchange < 0 ? s.bear : s.bull}>({isNum(leg?.pchange) ? `${leg.pchange >= 0 ? '+' : ''}${leg.pchange.toFixed(1)}%` : DASH})</span></td>
      <td>{leg?.volume_formatted || DASH}</td>
      <td>{fixed(leg?.iv, 1)}</td>
      <td className="left" data-flow-view={side}><Pill tone={fv.tone} title={fv.sentence}>{fv.chip}</Pill>{fv.view ? <span className={s.tiny}> {fv.view}</span> : null}</td>
    </>
  );
}

function CompactConfluenceTable({ rows, data, onOpenChart }) {
  const [columns, setColumns] = useState('KEY');
  const side = columns === 'CALLS' ? 'CALLS' : columns === 'PUTS' ? 'PUTS' : 'KEY';
  return (
    <div className={`${s.column} ${s.compactConfluence}`}>
      <BtnGroup label="Confluence columns" value={columns} onChange={setColumns}
        options={[['KEY', 'Key'], ['CALLS', 'Calls'], ['PUTS', 'Puts']]} />
      <div className={`${s.tableWrap} ${s.compactWrap}`}>
        <table className={`${s.table} ${s.compactTable}`}>
          <thead><tr><th className={s.sticky}>Strike</th>
            {side !== 'PUTS' && <th>Call · OI / Δ / LTP</th>}
            {side === 'KEY' && <th title="Corridor: OI difference and PCR">Puts vs calls</th>}
            {side !== 'CALLS' && <th>Put · OI / Δ / LTP</th>}
            {side !== 'CALLS' && <th>Score / bias</th>}
            {side === 'CALLS' && <th>Flow / score</th>}
          </tr></thead>
          <tbody>{rows.length ? rows.map(r => (
            <tr key={r.strike} className={r.step_tag === 'ATM' ? s.atmRow : undefined}>
              <td className={s.sticky}><strong>{fmtStrike(r.strike)}</strong> <Pill>{r.step_tag}</Pill>
                <div className={s.tiny}>{isNum(r.distance_pts) ? `${r.distance_pts > 0 ? '+' : ''}${r.distance_pts}` : DASH} pts</div></td>
              {side !== 'PUTS' && <td><strong>{r.ce?.oi_formatted || DASH}</strong> · {r.ce?.oi_chg_formatted || DASH}<br />₹{fixed(r.ce?.ltp, 1)} <span className={s.tiny}>{r.ce?.volume_formatted || DASH} vol</span></td>}
              {side === 'KEY' && <td>{r.oi_diff_formatted || DASH}<br /><span className={s.tiny}>PCR {fixed(r.pcr, 2)}</span></td>}
              {side !== 'CALLS' && <td><strong>{r.pe?.oi_formatted || DASH}</strong> · {r.pe?.oi_chg_formatted || DASH}<br />₹{fixed(r.pe?.ltp, 1)} <span className={s.tiny}>{r.pe?.volume_formatted || DASH} vol</span></td>}
              {side !== 'CALLS' && <td><strong>{fixed(r.confluence?.score, 1)}</strong><br /><Pill tone={biasTone(r.confluence?.final_bias)}>{enumLabel(r.confluence?.final_bias)}</Pill></td>}
              {side === 'CALLS' && <td>{r.ce?.buildup || DASH}<br />Score {fixed(r.confluence?.score, 1)} · {enumLabel(r.confluence?.final_bias)}</td>}
            </tr>
          )) : <tr><td colSpan={5} className="center">No strikes matched the active filter.</td></tr>}</tbody>
        </table>
      </div>
      <p className={s.caveat}>Pick Calls or Puts for contract detail; the full table is on the analysis page.</p>
    </div>
  );
}

export function ConfluenceTable({ data, filter, onOpenChart, compact = false }) {
  const rows = filterConfluence(data?.strikes, filter);
  if (compact) return <CompactConfluenceTable rows={rows} data={data} onOpenChart={onOpenChart} />;
  return (
    <div data-table-scroll="" className={s.tableWrap}>
      <table className={s.table}>
        <thead>
          <tr><th className={s.sticky}>Strike (anchor)</th><th colSpan={6} className="center">Call (CE) contract &amp; positioning</th><th colSpan={2} className="center">Corridor flow</th>
            <th colSpan={6} className="center">Put (PE) contract &amp; positioning</th><th colSpan={4} className="center">Price confirmation</th>
            <th colSpan={3} className="center">Final confluence &amp; verdict</th><th>Chart</th></tr>
          <tr><th className={s.sticky}>Price / tag</th>
            <th title="Call open interest">OI</th><th title="Change in call OI over the window">ΔOI</th><th>LTP</th><th>Vol</th><th title={modelIvNote()}>Model IV</th><th className="left">Flow / view</th>
            <th title="PE OI - CE OI">ΔDiff</th><th title="Strike PCR (PE OI / CE OI)">PCR</th>
            <th>OI</th><th>ΔOI</th><th>LTP</th><th>Vol</th><th title={modelIvNote()}>Model IV</th><th className="left">Flow / view</th>
            <th title="Trailing trend line of the underlying (ATR based)">Trend line</th><th title="tanh((close - EMA) / ATR) of the underlying">TrendDir</th>
            <th title="Strike vs max pain (MaxPainGravity, the original's Shonya)">Max pain</th><th title="Strike position between the OI walls (CorridorPosition, the original's Proximity)">Between walls</th>
            <th title={SCORE_NOTE}>Score</th><th>Bias</th><th className="left">Signal &amp; interpretation</th><th>5m chart</th></tr>
        </thead>
        <tbody>
          {rows.length ? rows.map(r => {
            const ind = r.indicators || {};
            return (
              <tr key={r.strike} className={r.step_tag === 'ATM' ? s.atmRow : undefined}
                title={`${fmtStrike(r.strike)} · CE: ${legFlowView(r.ce, 'CE').sentence} · PE: ${legFlowView(r.pe, 'PE').sentence}`}>
                <td className={s.sticky}><strong>{fmtStrike(r.strike)}</strong> <Pill>{r.step_tag}</Pill>
                  <div className={s.tiny}>{isNum(r.distance_pts) ? `${r.distance_pts > 0 ? '+' : ''}${r.distance_pts}` : DASH} pts | CE:{r.moneyness_ce} PE:{r.moneyness_pe}</div></td>
                <LegCells leg={r.ce} side="CE" />
                <td>{r.oi_diff_formatted || DASH}</td>
                <td>{fixed(r.pcr, 2)}</td>
                <LegCells leg={r.pe} side="PE" />
                <td title={ind.ind1?.state}>{ind.ind1?.detail || enumLabel(ind.ind1?.state)}</td>
                <td title={ind.ind2?.desc}>{ind.ind2?.detail || (isNum(ind.ind2?.strength) ? ind.ind2.strength.toFixed(2) : enumLabel(ind.ind2?.state))}</td>
                <td>{ind.ind3?.detail || enumLabel(ind.ind3?.state)}</td>
                <td>{ind.ind4?.detail || (isNum(ind.ind4?.per) ? `${ind.ind4.per}%` : DASH)}</td>
                <td><strong>{fixed(r.confluence?.score, 1)}</strong></td>
                <td><Pill tone={biasTone(r.confluence?.final_bias)}>{enumLabel(r.confluence?.final_bias)}</Pill></td>
                <td className="wrap"><div>{r.confluence?.signal || DASH}</div><div className={`${s.tiny} ${s.muted}`}>{r.confluence?.interpretation || DASH}</div></td>
                <td><button type="button" className={s.btn} aria-label={`Open ${data.symbol} ${fmtStrike(r.strike)} call chart`} onClick={() => onOpenChart && onOpenChart(data.symbol, r.strike, 'CE')}>CE</button>{' '}
                  <button type="button" className={s.btn} aria-label={`Open ${data.symbol} ${fmtStrike(r.strike)} put chart`} onClick={() => onOpenChart && onOpenChart(data.symbol, r.strike, 'PE')}>PE</button></td>
              </tr>
            );
          }) : <tr><td colSpan={23} className="center">No strikes matched the active filter &quot;{filter}&quot;.</td></tr>}
        </tbody>
      </table>
      {data?.excluded_strikes?.length ? <p className={s.caveat}>Left out: {data.excluded_strikes.map(x => `${fmtStrike(x.strike)} (${x.reason})`).join('; ')}</p> : null}
      {data?.change_basis ? <p className={s.caveat}>ΔOI and price change {data.change_window || 'since the first snapshot of the session'}: {data.change_basis}. {data.oi_unit ? `OI ${data.oi_unit}.` : ''}</p> : null}
    </div>
  );
}

export function ConfluenceView({ symbol, setSymbol, range, setRange, filter, setFilter, data, error, loading, session, now, onOpenChart, compact = false }) {
  return (
    <div className={s.column}>
      <Panel title="Option confluence analysis (ATM ± 2)" actions={<Pill tone={data?.source === 'KITE_LIVE' ? 'live' : 'neutral'}>{data?.source ? plainCode(data.source) : 'no data'}</Pill>}>
        <p className={`${s.small} ${s.muted}`}>Chain + build-up + trend line &amp; trend direction + confluence score (untested weights).</p>
        <div className={s.headerGroup}>
          <span className={s.tiny}>Index</span>
          <BtnGroup label="Confluence index" value={symbol} onChange={setSymbol} options={SYMBOLS.map(x => [x, x])} />
          <span className={s.tiny}>Strikes near the price</span>
          <BtnGroup label="Confluence corridor" value={range} onChange={setRange} options={[[2, 'ATM ± 2 (5)'], [3, '± 3 (7)'], [5, '± 5 (11)']]} />
          <BtnGroup label="Confluence filter" value={filter} onChange={setFilter}
            options={[['ALL', 'All'], ['BULLISH', 'Bullish'], ['BEARISH', 'Bearish'], ['HIGH_SCORE', 'High score (≥65 or ≤35, not yet tested on past data)']]} />
        </div>
        <DataStateBar data={data} error={error} loading={loading} session={session} now={now} />
      </Panel>
      {!data ? <EmptyState state="waiting" what={`confluence data for ${symbol}`} /> : <>
        <Panel><ConfluenceSummary data={data} /></Panel>
        <Panel><ConfluenceTable data={data} filter={filter} onOpenChart={onOpenChart} compact={compact} /></Panel>
      </>}
    </div>
  );
}

export default function OptionConfluenceTab({ session, now, onOpenChart, initialSymbol = 'NIFTY', compact = false }) {
  const [symbol, setSymbol] = useState(initialSymbol);
  const [range, setRange] = useState(2);
  const [filter, setFilter] = useState('ALL');
  const q = useInsight(INSIGHT_QUERIES.confluence(symbol, range));
  return <ConfluenceView {...{ symbol, setSymbol, range, setRange, filter, setFilter, session, now, onOpenChart, compact }} {...q} />;
}
