'use client';
import { useContext, useState } from 'react';
import s from './MarketInsight.module.css';
import { indexName } from '@/lib/indices';
import { INSIGHT_QUERIES, useInsight } from '@/hooks/useMarketInsight';
import { BtnGroup, DataStateBar, PageSpotContext, pageSpotOf, Panel } from './ui';
import { isMarkWord, markLabel, NO_TRADES, readMark } from './lib/read-marks';
import EmptyState from '@/components/ui/EmptyState';
import FactTiles from '@/components/ui/FactTiles';
import { DASH, enumLabel, isNum, price, strike as fmtStrike } from './lib/format';
import { fixed } from '@/lib/ui-core/money.js';
import { buildupLabel, chipTone, modelIvNote, SCORE_NOTE, SYMBOLS } from './lib/labels';
import { plainCode } from '@/lib/plain-words';
import { expiryDay } from './model';
import { NOT_TRADED } from './options-model';
import { DataTable } from '@/components/ui';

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
 * five tiles leaving a hole): the summary as six tiles of the one tile grid (components/ui FactTiles), in plain words.
 * The service's own indicator names (CorridorPosition, MaxPainGravity, the original's Shonya / Proximity) are tooltips.
 */
/**
 * T-3980 (live 17 Nov 2026: BANKEX 'STRONG BULLISH 100/100' from a read with 5 of 9 parts unread, on the 31 Dec series
 * under 'Nearest expiry'): the lean tile's word and score, honest about a partial read. The service withholds the score
 * and says PARTIAL when a whole group is unread and never says STRONG for a partial read; an older answer (no
 * `components_read`) that is PARTIAL loses the STRONG word here too. A read of another expiry than the page's nearest
 * gives no word at all. Returns { word, score, tone, note } (note: one short line, or '').
 */
export function confluenceLean(data, nearest = null) {
  const sm = data?.summary || {};
  const comps = Array.isArray(sm.components) ? sm.components : [];
  const total = sm.components_total ?? comps.length;
  const read = sm.components_read ?? comps.filter(c => c.status === 'OK').length;
  const parts = total ? `${read} of ${total} parts read` : 'some parts unread';
  // T-3980 / T-3981: a chain that is not live or did not trade near the price states no lean and no score (the service
  // withholds both; an older answer is marked here the same way): its words, never a direction
  const mark = readMark(data);
  if (mark) return { word: mark.label, score: null, tone: 'watch', note: mark.reason ? `${mark.label}: ${mark.reason}` : mark.short, marked: true };
  if (nearest && data?.expiry && data.expiry !== nearest) {
    return { word: 'Not shown', score: null, tone: 'watch', note: `Read on the ${expiryDay(data.expiry)} expiry, not the nearest (${expiryDay(nearest)})` };
  }
  if (sm.overall_bias === 'PARTIAL') return { word: 'Partial read', score: null, tone: 'watch', note: `${parts}: no combined score` };
  const partial = data?.status === 'PARTIAL';
  const word = partial ? String(sm.overall_bias || '').replace(/^STRONG /, '') : sm.overall_bias;
  return { word, score: sm.confluence_score ?? null, tone: biasTone(word), note: partial ? `Partial: ${parts}` : '' };
}

/** T-3980: one strike row's word: the service's NOT_LIVE / NO_TRADES (or, when the whole read is marked, that mark) in
 *  words, else the bias as the service gave it. */
export function rowBias(row, mark) {
  const given = row?.confluence?.final_bias;
  if (mark) return markLabel(mark.word);
  return isMarkWord(given) ? markLabel(given) : enumLabel(given);
}

/** The most-crowded put strike and call strike are one and the same strike (a thin chain, or a pin). */
export const sameWall = sm => isNum(sm?.strong_support) && sm.strong_support === sm.strong_resistance;

export function ConfluenceSummary({ data, nearest = null }) {
  const pageSpot = useContext(PageSpotContext);
  const sm = data?.summary || {};
  const i1 = sm.indicator_1 || {}, i2 = sm.indicator_2 || {}, i3 = sm.indicator_3 || {}, i4 = sm.indicator_4 || {};
  const near = `${data?.range ?? DASH} strikes each side`;
  const expiry = data?.expiry ? expiryDay(data.expiry) : '';
  const lean = confluenceLean(data, nearest);
  // T-4019: a chain nobody traded near the price states no crowded strike here either (the tiles' rule)
  const untraded = readMark(data)?.word === NO_TRADES || data?.near_price?.state === NO_TRADES;
  // T-4002 (live 17 Nov 2026: 'Price against max pain: AboveBetween the largest put and call strikes: 72%'): each
  // reading under a tile is its own line (a block), never inline spans that run into each other
  const lines = (...xs) => <>{xs.filter(Boolean).map(([key, title, body]) => <div key={key} className={s.statSub} data-tile-line={key} title={title || undefined}>{body}</div>)}</>;
  const tiles = [
    { key: 'price', label: `${data?.symbol ? indexName(data.symbol) : ''} price`, value: `₹${price(pageSpotOf(pageSpot, data?.symbol, data?.spot_price), 1)}`,
      foot: `Strike at the price ${fmtStrike(data?.atm_strike)} · step ${data?.strike_step ?? DASH} pts${expiry ? ` · expiry ${expiry}` : ''}` },
    { key: 'lean', label: 'Lean near the price',
      value: <><span className="ui-chip" data-tone={chipTone(lean.tone)} data-lean-word="">{enumLabel(lean.word)}</span>{lean.score !== null ? ` ${fixed(lean.score, 1)}` : ''}</>, unit: lean.score !== null ? '/100' : undefined,
      foot: lines(lean.note ? ['partial', '', <strong data-testid="confluence-partial">{lean.note}</strong>] : null, ['pcr', `Corridor PCR (ATM ± ${data?.range ?? DASH} strikes); confluence score of untested weights`, <>Puts vs calls, near the price ({near}): <strong>{fixed(sm.corridor_pcr, 2)}</strong></>],
        ['diff', '', <>Change in open puts minus calls: <strong>{sm.corridor_oi_chg_diff_formatted || DASH}</strong></>]) },
    // T-4191 (live 19 Nov: NIFTY FPI 150 'Most open positions 1570 / 1570', Puts 1570, Calls 1570): one strike holding the
    // most puts and the most calls is said once, as one fact
    untraded ? { key: 'most', label: 'Most open positions', value: 'Not traded', foot: NOT_TRADED }
    : { key: 'most', label: 'Most open positions', value: sameWall(sm) ? fmtStrike(sm.strong_support) : `${fmtStrike(sm.strong_support)} / ${fmtStrike(sm.strong_resistance)}`,
      foot: sameWall(sm) ? lines(['same', '', <>Puts and calls are both most open at this one strike</>])
        : lines(['puts', '', <>Puts: <strong>{fmtStrike(sm.strong_support)}</strong></>], ['calls', '', <>Calls: <strong>{fmtStrike(sm.strong_resistance)}</strong></>]) },
    { key: 'flow', label: 'Call and put flow', value: sm.ce_positioning || sm.pe_positioning ? 'Calls · Puts' : null,
      foot: lines(['ce', '', `Calls: ${sm.ce_positioning || DASH}`], ['pe', '', `Puts: ${sm.pe_positioning || DASH}`]) },
    { key: 'trend', label: 'Trend', value: enumLabel(i1.state),
      foot: lines(['line', '', `Trend line: ${enumLabel(i1.state)}${i1.position ? ` (${String(i1.position).toLowerCase()}${isNum(i1.value) ? ` ${fixed(i1.value, 1)}` : ''})` : ''}`],
        ['strength', i2.name || 'TrendDir', `Trend strength: ${isNum(i2.strength) ? `${i2.strength > 0 ? '+' : ''}${i2.strength.toFixed(2)}` : enumLabel(i2.state)}`]) },
    { key: 'pain', label: 'Max pain and the walls', value: enumLabel(i3.state),
      foot: lines(['mp', `Shonya / ${i3.name || 'MaxPainGravity'}`, <>Price against max pain: <strong>{enumLabel(i3.state)}</strong></>],
        ['walls', `Proximity / ${i4.name || 'CorridorPosition'}`, <>Between the largest put and call strikes: <strong>{isNum(i4.per) ? `${i4.per.toFixed(0)}%` : DASH}</strong></>]) },
  ];
  return <FactTiles tiles={tiles} label="Option tables summary" testId="confluence-summary" />;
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

/** T-3793: one leg's six columns of the full agreement table (OI, change, price, volume, model IV, flow and view). */
function legColumns(side) {
  const k = side === 'CE' ? 'ce' : 'pe';
  const leg = r => r[k] || {};
  return [
    { key: `${k}-oi`, header: 'OI', render: r => leg(r).oi_formatted || DASH },
    { key: `${k}-doi`, header: 'ΔOI', label: 'OI change', render: r => leg(r).oi_chg_formatted || DASH },
    { key: `${k}-ltp`, header: 'LTP', label: 'Last price', render: r => { const l = leg(r); return <>₹{fixed(l.ltp, 1)} <span className={isNum(l.pchange) && l.pchange < 0 ? s.bear : s.bull}>({isNum(l.pchange) ? `${l.pchange >= 0 ? '+' : ''}${l.pchange.toFixed(1)}%` : DASH})</span></>; } },
    { key: `${k}-vol`, header: 'Vol', label: 'Volume', render: r => leg(r).volume_formatted || DASH },
    { key: `${k}-iv`, header: <span title={modelIvNote()}>Model IV</span>, label: 'Model IV', render: r => fixed(leg(r).iv, 1) },
    { key: `${k}-flow`, header: 'Flow / view', align: 'start', cellData: { 'data-flow-view': side }, render: r => { const fv = legFlowView(leg(r), side); return <><span className="ui-chip" data-tone={chipTone(fv.tone)} title={fv.sentence}>{fv.chip}</span>{fv.view ? <span className={s.tiny}> {fv.view}</span> : null}</>; } },
  ].map(c => ({ align: 'end', ...c }));
}

function CompactConfluenceTable({ rows, data, onOpenChart }) {
  const [columns, setColumns] = useState('KEY');
  const mark = readMark(data);   // T-3980: a marked read shows no score and no direction on any strike
  const score = r => (mark ? null : r.confluence?.score ?? null);
  const bias = r => rowBias(r, mark);
  const tone = r => (mark || isMarkWord(r.confluence?.final_bias) ? undefined : chipTone(biasTone(r.confluence?.final_bias)));
  const side = columns === 'CALLS' ? 'CALLS' : columns === 'PUTS' ? 'PUTS' : 'KEY';
  return (
    <div className={`${s.column} ${s.compactConfluence}`}>
      <BtnGroup label="Confluence columns" value={columns} onChange={setColumns}
        options={[['KEY', 'Key'], ['CALLS', 'Calls'], ['PUTS', 'Puts']]} />
      {/* owner 16 Nov 2026 (Option chain item 9): the shared DataTable, no box of its own; the ATM row's tag chip is marked,
          figures in tabular digits, the unit once in the header */}
      <div className={s.compactWrap}>
        <DataTable label="Where readings agree, near the price" rows={rows} rowKey={r => String(r.strike)}
          empty={<p className="ui-state">No strikes matched the active filter.</p>}
          columns={[
            { key: 'strike', header: 'Strike', sortValue: r => r.strike, render: r => <><strong className={s.num}>{fmtStrike(r.strike)}</strong> <span className="ui-chip" data-tone={r.step_tag === 'ATM' ? 'act' : undefined} data-atm={r.step_tag === 'ATM' ? 'true' : undefined}>{r.step_tag}</span>
              <div className={`${s.tiny} ${s.num}`}>{isNum(r.distance_pts) ? `${r.distance_pts > 0 ? '+' : ''}${r.distance_pts}` : DASH} pts</div></> },
            ...(side !== 'PUTS' ? [{ key: 'ce', header: 'Calls: OI, change, last price (₹)', label: 'Calls', align: 'end', render: r => <span className={s.num}><strong>{r.ce?.oi_formatted || DASH}</strong> · {r.ce?.oi_chg_formatted || DASH}<br />{fixed(r.ce?.ltp, 1)} <span className={s.tiny}>{r.ce?.volume_formatted || DASH} vol</span></span> }] : []),
            ...(side === 'KEY' ? [{ key: 'diff', header: 'Puts vs calls (OI difference, PCR)', label: 'Puts vs calls', align: 'end', render: r => <span className={s.num}>{r.oi_diff_formatted || DASH}<br /><span className={s.tiny}>PCR {fixed(r.pcr, 2)}</span></span> }] : []),
            ...(side !== 'CALLS' ? [{ key: 'pe', header: 'Puts: OI, change, last price (₹)', label: 'Puts', align: 'end', render: r => <span className={s.num}><strong>{r.pe?.oi_formatted || DASH}</strong> · {r.pe?.oi_chg_formatted || DASH}<br />{fixed(r.pe?.ltp, 1)} <span className={s.tiny}>{r.pe?.volume_formatted || DASH} vol</span></span> },
              { key: 'score', header: 'Score and bias', label: 'Score', align: 'end', sortValue: score, render: r => <><strong className={s.num}>{fixed(score(r), 1)}</strong><br /><span className="ui-chip" data-tone={tone(r)} title={r.confluence?.signal || mark?.reason || undefined}>{bias(r)}</span></> }] : []),
            ...(side === 'CALLS' ? [{ key: 'flow', header: 'Flow and score', render: r => <>{r.ce?.buildup || DASH}<br />Score <span className={s.num}>{fixed(score(r), 1)}</span> · {bias(r)}</> }] : []),
          ]} />
      </div>
      <p className={s.caveat}>Pick Calls or Puts for contract detail; the full table is on the analysis page.</p>
    </div>
  );
}

export function ConfluenceTable({ data, filter, onOpenChart, compact = false }) {
  const rows = filterConfluence(data?.strikes, filter);
  const mark = readMark(data);   // T-3980
  if (compact) return <CompactConfluenceTable rows={rows} data={data} onOpenChart={onOpenChart} />;
  // T-3793: the full agreement table is the shared DataTable with its column groups (stacked rows on a phone)
  const ce = legColumns('CE'), pe = legColumns('PE');
  const columns = [
    { key: 'strike', header: 'Price / tag', label: 'Strike', sortValue: r => r.strike, render: r => <><strong className={s.num}>{fmtStrike(r.strike)}</strong> <span className="ui-chip">{r.step_tag}</span>
      <div className={s.tiny}>{isNum(r.distance_pts) ? `${r.distance_pts > 0 ? '+' : ''}${r.distance_pts}` : DASH} pts | CE:{r.moneyness_ce} PE:{r.moneyness_pe}</div></> },
    ...ce,
    { key: 'diff', header: 'ΔDiff', label: 'Puts minus calls OI', align: 'end', render: r => r.oi_diff_formatted || DASH },
    { key: 'pcr', header: 'PCR', label: 'Strike PCR', align: 'end', sortValue: r => r.pcr ?? null, render: r => fixed(r.pcr, 2) },
    ...pe,
    { key: 'ind1', header: 'Trend line', render: r => r.indicators?.ind1?.detail || enumLabel(r.indicators?.ind1?.state) },
    { key: 'ind2', header: 'TrendDir', label: 'Trend direction', render: r => { const i = r.indicators?.ind2; return i?.detail || (isNum(i?.strength) ? i.strength.toFixed(2) : enumLabel(i?.state)); } },
    { key: 'ind3', header: 'Max pain', render: r => r.indicators?.ind3?.detail || enumLabel(r.indicators?.ind3?.state) },
    { key: 'ind4', header: 'Between walls', render: r => { const i = r.indicators?.ind4; return i?.detail || (isNum(i?.per) ? `${i.per}%` : DASH); } },
    { key: 'score', header: <span title={SCORE_NOTE}>Score</span>, label: 'Score', align: 'end', sortValue: r => (mark ? null : r.confluence?.score ?? null), render: r => <strong className={s.num}>{fixed(mark ? null : r.confluence?.score, 1)}</strong> },
    { key: 'bias', header: 'Bias', render: r => <span className="ui-chip" data-tone={mark || isMarkWord(r.confluence?.final_bias) ? undefined : chipTone(biasTone(r.confluence?.final_bias))} title={r.confluence?.signal || mark?.reason || undefined}>{rowBias(r, mark)}</span> },
    { key: 'signal', header: 'Signal & interpretation', label: 'Signal', render: r => <><div>{r.confluence?.signal || DASH}</div><div className={`${s.tiny} ${s.muted}`}>{r.confluence?.interpretation || DASH}</div></> },
    { key: 'chart', header: '5m chart', render: r => <><button type="button" className={s.btn} aria-label={`Open ${data.symbol} ${fmtStrike(r.strike)} call chart`} onClick={() => onOpenChart && onOpenChart(data.symbol, r.strike, 'CE')}>CE</button>{' '}
      <button type="button" className={s.btn} aria-label={`Open ${data.symbol} ${fmtStrike(r.strike)} put chart`} onClick={() => onOpenChart && onOpenChart(data.symbol, r.strike, 'PE')}>PE</button></> },
  ];
  const groups = [{ label: 'Strike (anchor)', keys: ['strike'] }, { label: 'Call (CE) contract & positioning', keys: ce.map(c => c.key) }, { label: 'Corridor flow', keys: ['diff', 'pcr'] },
    { label: 'Put (PE) contract & positioning', keys: pe.map(c => c.key) }, { label: 'Price confirmation', keys: ['ind1', 'ind2', 'ind3', 'ind4'] },
    { label: 'Final confluence & verdict', keys: ['score', 'bias', 'signal'] }, { label: 'Chart', keys: ['chart'] }];
  return (
    <div className={s.column}>
      <DataTable label="Where readings agree, every column" columns={columns} groups={groups} rows={rows} rowKey={r => String(r.strike)}
        rowAttrs={r => ({ className: r.step_tag === 'ATM' ? s.atmRow : undefined, title: `${fmtStrike(r.strike)} · CE: ${legFlowView(r.ce, 'CE').sentence} · PE: ${legFlowView(r.pe, 'PE').sentence}` })}
        empty={<p className="ui-state">No strikes matched the active filter.</p>} />
      {data?.excluded_strikes?.length ? <p className={s.caveat}>Left out: {data.excluded_strikes.map(x => `${fmtStrike(x.strike)} (${x.reason})`).join('; ')}</p> : null}
      {data?.change_basis ? <p className={s.caveat}>ΔOI and price change {data.change_window || 'since the first snapshot of the session'}: {data.change_basis}. {data.oi_unit ? `OI ${data.oi_unit}.` : ''}</p> : null}
    </div>
  );
}

export function ConfluenceView({ symbol, setSymbol, range, setRange, filter, setFilter, data, error, loading, session, now, onOpenChart, compact = false, nearest = null }) {
  // T-3980: a partial read is never chipped plain Live
  const partial = data?.status === 'PARTIAL' || data?.summary?.overall_bias === 'PARTIAL';
  // T-3980: one freshness truth on the card: a chain not live or untraded near the price is never chipped Live (the state
  // line below says why, in the service's words)
  const mark = readMark(data);
  return (
    <div className={s.column}>
      <Panel title="Option confluence analysis (ATM ± 2)" actions={<span className="ui-chip" data-tone={chipTone(data?.source === 'KITE_LIVE' && !partial && !mark ? 'live' : 'neutral')}>{data?.source ? (mark ? mark.label : `${plainCode(data.source)}${partial ? ' · partial' : ''}`) : 'no data'}</span>}>
        <p className={`${s.small} ${s.muted}`}>Chain + build-up + trend line &amp; trend direction + confluence score (untested weights).</p>
        <div className={s.headerGroup}>
          {/* T-4191 (live 19 Nov 2026: a BANKEX card under a NIFTY 50 heading): in the page the index is the page's, picked once
              above (the chips of its tables); only the card shown alone keeps its own picker */}
          {compact ? null : <><span className={s.tiny}>Index</span>
            <BtnGroup label="Confluence index" value={symbol} onChange={setSymbol} options={SYMBOLS.map(x => [x, indexName(x)])} /></>}
          <span className={s.tiny}>Strikes near the price</span>
          <BtnGroup label="Confluence corridor" value={range} onChange={setRange} options={[[2, 'ATM ± 2 (5)'], [3, '± 3 (7)'], [5, '± 5 (11)']]} />
          <BtnGroup label="Confluence filter" value={filter} onChange={setFilter}
            options={[['ALL', 'All'], ['BULLISH', 'Bullish'], ['BEARISH', 'Bearish'], ['HIGH_SCORE', 'High score (≥65 or ≤35, not yet tested on past data)']]} />
        </div>
        <DataStateBar data={data} error={error} loading={loading} session={session} now={now} />
      </Panel>
      {!data ? <EmptyState state="waiting" what={`confluence data for ${indexName(symbol)}`} /> : <>
        <Panel><ConfluenceSummary data={data} nearest={nearest} /></Panel>
        <Panel><ConfluenceTable data={data} filter={filter} onOpenChart={onOpenChart} compact={compact} /></Panel>
      </>}
    </div>
  );
}

export default function OptionConfluenceTab({ session, now, onOpenChart, initialSymbol = 'NIFTY', compact = false, nearest = null }) {
  const [symbol, setSymbol] = useState(initialSymbol);
  const [range, setRange] = useState(2);
  const [filter, setFilter] = useState('ALL');
  const q = useInsight(INSIGHT_QUERIES.confluence(symbol, range));
  // T-3980: the page's nearest expiry belongs to the page's index only
  return <ConfluenceView {...{ symbol, setSymbol, range, setRange, filter, setFilter, session, now, onOpenChart, compact }} nearest={symbol === initialSymbol ? nearest : null} {...q} />;
}
