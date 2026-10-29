'use client';
import { useState } from 'react';
import Link from 'next/link';
import s from './InsightScreen.module.css';
import { DrawerLauncher, Facts, Fresh, Info, Pill, Seg, Tag, Term } from './parts';
import { TEACH } from './teach';
import { ladderRows } from './OiLadder';
import {
  BUILDUP_GLYPH, BUILDUP_ORDER, BUILDUP_WORD, QUESTIONS, ageText, buildupCounts, cardState, chainLeg, indicesWithSourceTime, countsWords, liquidity, liquidityChecks, lotsText, pcrWindows,
  pickerContracts,
} from './model';
import { SOURCE_PANELS } from './source-panels';
import { SmartMoneyBlock } from './SmartMoneyTab';
import { SignalBlock } from './SignalRadarTab';
import { sessionPoints, visibleStrikes } from './OiAnalyticsTab';
import { BuildupPill } from './ui';
import { DASH, clamp, fixed, isNum, lakhs, price, rupees, signed, strike as fmtStrike } from './lib/format';
import { formatOiLakh } from './oi-format';
import { addCutWords, doiBar, ivSmileModel } from './lib/charts';
import { axisPct } from '@/lib/chart-scale';
import { AGREEMENT_NOTE, MODEL_IV_LABEL, PCR_BAND, RULE_MATCH, SCORE_NOTE, UNCALIBRATED, modelIvNote, patternName, patternText } from './lib/labels';
import { CODES } from '@/lib/plain-words';

// T-392.3 questions, T-895 redesign (owner 17 Oct: cards in columns, no lengthy text, self-explanatory). Each question view is
// two columns of self-contained cards: the ANSWER card (the question, its key facts stacked, its freshness chip, an ⓘ with
// the why, and the drawer buttons) and one or two DETAIL cards with the visual. Long explanations live behind ⓘ; tables
// that need more room open in drawers. Every field of the T-387 checklist sits in one of these places
// (tests/market-insight-fields.test.jsx, LOCATIONS).

export const OLD_TAB = Object.fromEntries(SOURCE_PANELS);   // id -> source panel label for field provenance
const qTitle = id => QUESTIONS.find(q => q.id === id)?.title;

// T-898 (audit M18): the window each answer compares with. Chain ΔOI (q1, q3) is vs the previous session; the ATM ±2
// build-up and the rule readings (q2, ref) are measured since the first snapshot of the same day.
const SAME_DAY = new Set(['q2', 'q4', 'ref']);

/** A self-contained card: title, ⓘ, freshness chip, body. `wide` content never spans the page (owner, 17 Oct). */
export function MiCard({ name, title, info, infoLabel, st, data, staleAfter, tag, children, className, testid }) {
  return (
    <section className={`${s.mcard} ${className || ''}`} data-mi-card={name} data-testid={testid}>
      <header className={s.mcardHead}>
        <h3 className={s.mcardTitle}>{title}</h3>
        {info ? <Info label={infoLabel || (typeof title === 'string' ? title : name)}>{info}</Info> : null}
        <span className={s.grow} />
        {tag}
        {st !== undefined ? <Fresh st={st} data={data} staleAfter={staleAfter} /> : null}
      </header>
      {children}
    </section>
  );
}

/** The answer card: the question, its facts (stacked), the drawers it opens and the Learn line when Learn is on. */
function AnswerCard({ id, ctx, facts, chips = null, drawers = [], extra = null, query, noDelta = false }) {
  const st = cardState(query, ctx);
  const teach = TEACH[id] || TEACH.ref;
  const delta = id === 'q5' || noDelta ? null : SAME_DAY.has(id) ? (ctx.windowText || 'since the first snapshot of the session') : ctx.baselineText;
  // Card fit (23 Oct): inside a grid card the answer is its facts as rows plus the age / window line; the whole view
  // (visuals, tables, drawer buttons) is the card's drawer (click its title). Nothing hides behind a 4,000 px scroll.
  if (ctx.compact) {
    return (
      <div className={s.cardQ} data-question-compact={id}>
        <dl className={s.cardRows} data-testid="mi-facts-compact">
          {facts.filter(Boolean).map(f => (
            <div key={f.label} title={f.title || (typeof f.sub === 'string' ? f.sub : undefined)} data-fact={f.id || undefined}>
              <dt>{f.label}</dt>
              <dd title={f.title || (typeof f.sub === 'string' ? f.sub : undefined)}>{f.value}</dd>
              {typeof f.sub === 'string' && f.sub ? <dd className={s.dim} title={f.sub}>{f.sub}</dd> : null}
            </div>
          ))}
        </dl>
        {/* the age chip last: its width changes ("30 s" -> "1 min") and nothing follows it to be moved */}
        <p className={s.delta} data-compact-line>
          <Fresh st={st} data={query?.data} staleAfter={ctx.staleAfter} />
          {chips || delta ? <span className={s.deltaText} title={delta ? `Δ ${delta}` : 'Readings are context, never a recommendation'}>{chips}{chips && delta ? ' ' : ''}{delta ? `Δ ${delta}` : ''}</span> : null}
        </p>
        {extra}
      </div>
    );
  }
  return (
    <MiCard name="answer" title={qTitle(id)} st={st} data={query?.data} staleAfter={ctx.staleAfter} className={s.answerCard}
      info={<>{id === 'ref' ? `${TEACH.q4.why} ` : ''}{teach.why} {teach.learn} <span className={s.terms}>Terms: {teach.terms.map(t => <Term key={t} id={t} onOpen={ctx.actions.openTerm} />)}</span> Readings are context, never a recommendation.</>}>
      <Facts items={facts} tour={ctx.tourTarget === 'answer'} />
      {delta || chips ? <p className={s.delta}>{chips}{chips && delta ? ' ' : ''}{delta ? `Δ ${delta}` : ''}</p> : null}
      {ctx.learn ? <p className={s.learnLine}><strong>Learn:</strong> {teach.learn}</p> : null}
      <div className={`${s.tools} ${ctx.tourTarget === 'drawers' ? s.tourTarget : ''}`} data-tour="drawers">
        {drawers.map(d => <DrawerLauncher key={d} id={d} onOpen={ctx.actions.openDrawer} />)}
        {extra}
      </div>
    </MiCard>
  );
}

/** Two columns of cards: the answer card with one side card under it | the main detail card(s). */
function View({ ctx, answer, glance = null, side, children, split = false }) {
  // T-1609: a wide one-row card (change in OI, 1366 x 768: a 124 px body) puts the facts and the picture side by side;
  // stacked, the ATM +-2 rows fell below the body (it hides overflow) and the third strike row was cut
  if (ctx.compact) return split ? <div className={s.cardSplit} data-card-split>{answer}{glance}</div> : <>{answer}{glance}</>;
  return <><div className={s.colA}>{answer}{side}</div><div className={s.detail} data-testid="mi-visual">{children}</div></>;
}

const pts = v => (isNum(v) ? `${signed(Math.round(v), 0)} pts` : 'n/a');

// ── Q1 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function Q1View({ ctx }) {
  const oi = ctx.data.oi?.data || {};
  const { walls, frozen, entry } = ctx;
  const st = cardState(ctx.data.oi, ctx);
  const side = w => (w ? `${formatOiLakh(w.oi)} L · ${frozen.frozen ? 'n/a (spot frozen)' : pts(w.distance)}` : 'not reported');
  const sideTitle = (w, name) => (w ? `${name} ${fmtStrike(w.strike)}: ${lakhs(w.oi)} units (${lotsText(w.oi, ctx.lotSize)}), runner-up ${fmtStrike(w.runnerUp)}, margin ${w.margin ?? DASH}%${w.weak ? ' (WEAK)' : ''}` : undefined);
  const facts = [
    { label: 'Put OI max', value: fmtStrike(walls?.put?.strike), sub: side(walls?.put), title: sideTitle(walls?.put, 'Largest put OI') },
    { label: 'Call OI max', value: <>{fmtStrike(walls?.call?.strike)}{walls?.call?.weak ? <span className={s.weak}>WEAK</span> : null}</>, sub: side(walls?.call),
      title: sideTitle(walls?.call, 'Largest call OI') },
    { label: 'Max pain', value: isNum(oi.max_pain) ? fmtStrike(oi.max_pain) : DASH, sub: 'descriptive only', title: 'The strike where the summed intrinsic value of all open options at expiry is smallest; no evidence it attracts price.' },
    { label: 'Between them', value: isNum(walls?.rangePts) ? `${walls.rangePts} pts` : DASH, sub: 'largest put ↔ call' },
  ];
  return (
    <View ctx={ctx} answer={<AnswerCard id="q1" ctx={ctx} facts={facts} drawers={['oiTable', 'oi']} query={ctx.data.oi} />} side={
      <MiCard name="pcr" title="PCR (OI) by window" st={cardState(ctx.data.atm, ctx)} data={entry || ctx.data.atm?.data} staleAfter={ctx.staleAfter} className={s.grow1}
        info={`Puts per call over a named strike window; ±20 is the recorded ATM ±20 window. 1.00 = parity, arithmetic, not a signal. The ${fixed(PCR_BAND.bearishBelow, 2)} / ${fixed(PCR_BAND.bullishAbove, 2)} ticks are the page's PCR band: ${UNCALIBRATED}, no primary source; a high PCR can mean put writing or put hedging.`}>
        <PcrGauge entry={entry} oi={oi} />
      </MiCard>}>
      <MiCard name="doi" title="ΔOI by strike" st={st} data={oi} staleAfter={ctx.staleAfter} className={s.grow1}
        info={`OI change per strike, ATM ±10, in lakh units: ${oi.change_basis || ctx.baselineText}. Calls left bar, puts right bar of each strike; up = added, down = closed. ${walls?.caveat || 'No evidence that the largest-OI strike acts as support or resistance.'}`}>
        <DeltaOiBars rows={ladderRows(ctx.useLastSessionOi ? oi.last_session : oi).reverse()} baselineText={ctx.baselineText} lotSize={ctx.lotSize} />
      </MiCard>
    </View>
  );
}

/** ΔOI per strike as paired columns (CE, PE) from a zero line: added above, closed below. */
export function DeltaOiBars({ rows, baselineText }) {
  if (!rows.length) return <p className={s.dim}>Change in open interest is not available: no strike data in this snapshot.</p>;
  const max = Math.max(1, ...rows.flatMap(r => [Math.abs(r.ce_oi_chg || 0), Math.abs(r.pe_oi_chg || 0)]));
  const bar = (v, sideName) => {
    if (!isNum(v) || v === 0) return null;
    const h = `${(Math.abs(v) / max) * 50}%`;
    return <i data-bar data-side={sideName} style={v > 0 ? { height: h, bottom: '50%' } : { height: h, top: '50%' }} />;
  };
  return (
    <div className={s.doi} data-viz="doi-bars">
      <div className={s.doiScale}><span>+{formatOiLakh(max)} L</span><span>0</span><span>−{formatOiLakh(max)} L</span></div>
      <div className={s.doiPlot} role="img" aria-label={`ΔOI by strike, ${baselineText}`}>
        {rows.map(r => (
          <div key={r.strike} className={s.doiCol} data-strike={r.strike} data-atm={r.atm || undefined}
            title={`${fmtStrike(r.strike)} · ΔOI CE ${formatOiLakh(r.ce_oi_chg, { sign: true })} L · PE ${formatOiLakh(r.pe_oi_chg, { sign: true })} L`}>
            {bar(r.ce_oi_chg, 'CE')}{bar(r.pe_oi_chg, 'PE')}
          </div>
        ))}
      </div>
      <div className={s.doiAxis} aria-hidden="true">
        {rows.map((r, i) => <span key={r.strike} data-atm={r.atm || undefined}>{r.atm || i % 5 === 0 ? fmtStrike(r.strike) : ''}</span>)}
      </div>
      <div className={s.legend}><span className={s.keyCe}>■ CE</span><span className={s.keyPe}>■ PE</span><span>lakh units · {baselineText}</span></div>
    </div>
  );
}

/** PCR per named window on one 0.5-1.5 scale: parity tick at 1.00, the UNCALIBRATED band ticks, one marker per window. */
export function PcrGauge({ entry, oi }) {
  const pbw = entry?.pcr_by_window || {};
  const pcr = pcrWindows(entry, oi);
  const windows = [
    ['±2', isNum(pbw['ATM+-2']?.oi) ? pbw['ATM+-2'].oi : pcr.corridor],
    ['±5', isNum(pbw['ATM+-5']?.oi) ? pbw['ATM+-5'].oi : oi?.pcr_atm_5],
    ['±20', isNum(pbw.ALL_RECORDED?.oi) ? pbw.ALL_RECORDED.oi : pcr.recorded],
  ];
  const at = v => clamp((v - 0.5) * 100, 0, 100);
  return (
    <div className={s.gauge} data-viz="pcr-gauge">
      {windows.map(([w, v]) => (
        <div key={w} className={s.gaugeRow} data-window={w}>
          <span className={s.gaugeLabel}>{w}</span>
          <span className={s.gaugeTrack} role="img" aria-label={`PCR ${w}: ${fixed(v, 2)}`}>
            <b className={s.gaugeBand} style={{ left: `${at(PCR_BAND.bearishBelow)}%`, width: `${at(PCR_BAND.bullishAbove) - at(PCR_BAND.bearishBelow)}%` }} />
            <b className={s.gaugeParity} style={{ left: `${at(1)}%` }} />
            {isNum(v) ? <i style={{ left: `${at(v)}%` }} /> : null}
          </span>
          <span className={s.gaugeValue}>{fixed(v, 2)}</span>
        </div>
      ))}
      <div className={s.gaugeAxis} aria-hidden="true"><span>0.5</span><span>1.0 parity</span><span>1.5</span></div>
      <p className={s.dim}>shaded {fixed(PCR_BAND.bearishBelow, 2)}–{fixed(PCR_BAND.bullishAbove, 2)} band: {UNCALIBRATED}</p>
    </div>
  );
}

/** The full OI-by-strike table (drawer): OI and ΔOI per strike in lakh units with lots, ATM ±4 / ±10 / ±20. */
export function OiTable({ ctx }) {
  const [range, setRange] = useState(4);
  const oi = ctx.data.oi?.data || {};
  const { lotSize } = ctx;
  const rows = visibleStrikes([...(oi.strike_comparison || [])].sort((a, b) => a.strike - b.strike), oi.atm_strike, range);
  const max = Math.max(1, ...rows.flatMap(r => [r.ce_oi, r.pe_oi]).filter(isNum));
  const w = v => (isNum(v) ? { '--w': `${Math.round((v / max) * 100)}%` } : undefined);
  const change = oi.change_basis || ctx.baselineText;
  return (
    <div className={s.oiTable}>
      <Seg label="Strike window" value={range} onChange={setRange} options={[[4, 'ATM ±4'], [10, '±10'], [20, '±20']]} />
      {oi.oi_change_status && oi.oi_change_status !== 'READY' ? <Pill tone="act">OI change: {oi.oi_change_status}</Pill> : null}
      <div className={s.tblWrap}>
        <table className={s.tbl}>
          {/* T-608: lots sit under the L units in the same cell (5 columns instead of 7), so the table never scrolls sideways */}
          <thead><tr><th className={s.n}>CE ΔOI (L)</th><th className={s.n}>CE OI (L · lots)</th><th className={s.k}>Strike</th>
            <th className={s.n}>PE OI (L · lots)</th><th className={s.n}>PE ΔOI (L)</th></tr></thead>
          <tbody>
            {rows.length ? rows.map(r => (
              <tr key={r.strike} data-atm={r.is_atm ? 'true' : 'false'}>
                <td className={s.n}>{formatOiLakh(r.ce_oi_chg, { sign: true })}</td>
                <td className={`${s.n} ${s.shadeCe}`} style={w(r.ce_oi)}>{formatOiLakh(r.ce_oi)}<br /><span className={s.dim}>{lotsText(r.ce_oi, lotSize)}</span></td>
                <td className={s.k}>{fmtStrike(r.strike)}{r.is_atm ? ' ATM' : ''}{r.is_max_pain ? <><br /><span className={s.dim}>max pain</span></> : null}</td>
                <td className={`${s.n} ${s.shadePe}`} style={w(r.pe_oi)}>{formatOiLakh(r.pe_oi)}<br /><span className={s.dim}>{lotsText(r.pe_oi, lotSize)}</span></td>
                <td className={s.n}>{formatOiLakh(r.pe_oi_chg, { sign: true })}</td>
              </tr>
            )) : <tr><td colSpan={5} className={s.mu}>No strike OI in the OI payload yet.</td></tr>}
          </tbody>
        </table>
      </div>
      <p className={s.caveat}>Shading is proportional to OI. ΔOI {change}. Lots = units ÷ {lotSize ?? 'lot size (not reported)'}.</p>
    </div>
  );
}

// ── Q2 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function Q2View({ ctx }) {
  const { entry, data, lotSize, windowText } = ctx;
  const rows = [...(entry?.strikes_matrix || [])].sort((a, b) => b.strike - a.strike);
  const counts = buildupCounts(entry);
  const pressure = data.oi?.data?.pressure;
  const atmRow = rows.find(r => r.strike === entry?.atm_strike);
  const since = /\d\d:\d\d/.exec(windowText || '')?.[0];
  const facts = [
    // T-1534: build-up in words, short labels so the words stay whole in a 300 px card column (ATM ±2 is in the title);
    // no sub-line, so the words arriving after the first paint move nothing beside them
    { label: 'Calls', value: counts.strikes ? <span className={s.glyphRow}><AddCutCounts side={counts.ce} /></span> : DASH, title: `Calls, ATM ±2 build-up: ${countsWords(counts.ce)}` },
    { label: 'Puts', value: counts.strikes ? <span className={s.glyphRow}><AddCutCounts side={counts.pe} /></span> : DASH, title: `Puts, ATM ±2 build-up: ${countsWords(counts.pe)}` },
    { label: 'ATM strike PCR', value: isNum(atmRow?.strike_pcr) ? fixed(atmRow.strike_pcr, 2) : DASH, sub: 'put OI ÷ call OI' },
    { label: 'Window', value: since || DASH, sub: windowText },
  ];
  const cell = (leg, sideName, r) => (
    <td data-cell={sideName} data-strike={r.strike}
      title={`${fmtStrike(r.strike)} ${sideName}: OI ${leg?.oi_formatted || lakhs(leg?.oi)} (${lotsText(leg?.oi, lotSize)}), ΔOI ${leg?.oi_chg_formatted || DASH}, LTP ${rupees(leg?.ltp, 1)}${leg?.reading ? ` · ${leg.reading}` : ''}`}>
      <span className={s.glyph} aria-hidden="true">{BUILDUP_GLYPH[leg?.buildup] || BUILDUP_GLYPH.UNCLASSIFIED}</span> <BuildupPill value={leg?.buildup} side={sideName} />
      <span className={s.cellSub}>OI {leg?.oi_formatted || lakhs(leg?.oi)} · Δ {leg?.oi_chg_formatted || DASH}</span>
    </td>
  );
  return (
    <View ctx={ctx} split glance={<MirrorBars compact={Boolean(ctx.compact)} rows={rows.map(r => ({ strike: r.strike, atm: r.strike === entry?.atm_strike, ce: r.call?.oi_chg, pe: r.put?.oi_chg }))} />} answer={<AnswerCard id="q2" ctx={ctx} facts={facts} drawers={['lab', 'smartOi']} query={data.atm} />} side={
      <MiCard name="share" className={s.grow1} title="Share of open OI" st={cardState(data.oi, ctx)} data={data.oi?.data} staleAfter={ctx.staleAfter}
        info="Share of open OI over the recorded ATM ±20 window; OI does not show who wrote or holds a contract. Strike PCR = put OI ÷ call OI at one strike, on a 0.5 to 1.5 scale; 1.00 = parity, not a signal.">
        <div className={s.share} data-viz="share">
          {pressure ? <>
            <span className={s.shareBar} role="img" aria-label={`calls ${pressure.call_writer_pressure_pct} percent, puts ${pressure.put_writer_pressure_pct} percent of open OI`}>
              <i data-side="CE" style={{ width: `${pressure.call_writer_pressure_pct}%` }} /><i data-side="PE" style={{ width: `${pressure.put_writer_pressure_pct}%` }} />
            </span>
            <span className={s.num}>calls {pressure.call_writer_pressure_pct} % · puts {pressure.put_writer_pressure_pct} %</span>
          </> : <span className={s.dim}>not in the OI payload</span>}
        </div>
        <ScaleRows title="Strike PCR" rows={rows.map(r => [fmtStrike(r.strike), r.strike_pcr])} lo={0.5} hi={1.5} marks={[1]} format={v => fixed(v, 2)} />
      </MiCard>}>
      <MiCard name="buildup" title={`Build-up near the money · ATM ±2 · ${windowText}`} st={cardState(data.atm, ctx)} data={entry || data.atm?.data} staleAfter={ctx.staleAfter}
        info={`Counts: calls ${countsWords(counts.ce)}; puts ${countsWords(counts.pe)}. Strike PCR = put OI ÷ call OI at that one strike. ΔOI and classes ${windowText} (first recorded snapshot of the day). Build-up = the service's price-vs-OI quadrant: consistent with, not proof of, who traded.`}>
        <div className={s.bgrid} data-viz="buildup-grid">
          <table className={s.tbl}>
            <thead><tr><th>CE</th><th className={s.k}>Strike</th><th>PE</th><th className={s.n}>Strike PCR</th></tr></thead>
            <tbody>
              {rows.length ? rows.map(r => (
                <tr key={r.strike} data-atm={r.strike === entry?.atm_strike ? 'true' : 'false'}>
                  {cell(r.call, 'CE', r)}
                  <td className={s.k}>{fmtStrike(r.strike)}{r.step_tag ? <span className={s.dim}> {r.step_tag}</span> : null}</td>
                  {cell(r.put, 'PE', r)}
                  <td className={s.n}>{fixed(r.strike_pcr, 2)}</td>
                </tr>
              )) : <tr><td colSpan={4} className={s.mu}>No ATM ±2 rows for {ctx.symbol} yet{entry?.reason ? `: ${entry.reason}` : ''}.</td></tr>}
            </tbody>
          </table>
          <div className={s.legend}>{Object.entries(BUILDUP_GLYPH).map(([k, g]) => <span key={k}>{g} {BUILDUP_WORD[k].toLowerCase()}</span>)}</div>
        </div>
      </MiCard>
      <MiCard name="doi2" className={s.grow1} title={`ΔOI ${windowText} · ATM ±2`} st={cardState(data.atm, ctx)} data={entry || data.atm?.data} staleAfter={ctx.staleAfter}
        info={`OI change per strike ${windowText}, calls left and puts right, in lakh units. Same window as the build-up classes.`}>
        <MirrorBars rows={rows.map(r => ({ strike: r.strike, atm: r.strike === entry?.atm_strike, ce: r.call?.oi_chg, pe: r.put?.oi_chg }))} />
      </MiCard>
    </View>
  );
}

/** Values on one scale, one row each (label · track with reference ticks and a marker · value). */
export function ScaleRows({ title, rows, lo, hi, marks = [], format }) {
  const at = v => clamp(((v - lo) / (hi - lo)) * 100, 0, 100);
  return (
    <div className={s.gauge} data-viz="scale-rows">
      {title ? <span className={s.side}>{title}</span> : null}
      {rows.map(([label, v, extra]) => (
        <div key={label} className={s.gaugeRow}>
          <span className={s.gaugeLabel}>{label}</span>
          <span className={s.gaugeTrack} role="img" aria-label={`${title || ''} ${label}: ${isNum(v) ? format(v) : 'n/a'}`}>
            {marks.map(m => <b key={m} className={s.gaugeParity} style={{ left: `${at(m)}%` }} />)}
            {(extra || []).map(m => <b key={`x${m}`} className={s.gaugeTick} style={{ left: `${at(m)}%` }} />)}
            {isNum(v) ? <i style={{ left: `${at(v)}%` }} /> : null}
          </span>
          <span className={s.gaugeValue}>{isNum(v) ? format(v) : extra ? '' : DASH}</span>
        </div>
      ))}
    </div>
  );
}

/** T-1534: change in OI per strike as two-way bars. Each side's track has its zero line in the middle: OI added grows
 * away from the strike column, OI cut grows toward it (a lighter, hatched step), and the value carries its sign. */
const MIRROR_KEY = 'outward = OI added · ▨ toward the strike = OI cut';
export function MirrorBars({ rows, compact = false }) {
  if (!rows.length) return <p className={s.dim}>no ATM ±2 rows</p>;
  const max = Math.max(1, ...rows.flatMap(r => [Math.abs(r.ce || 0), Math.abs(r.pe || 0)]));
  const value = v => formatOiLakh(v, { sign: true }).replace(/^-/, '−');
  const track = (v, side) => {
    const b = doiBar(v, max, side);
    return <span className={s.mirrorTrack} data-side={side}>{b ? <i data-bar data-dir={b.dir} style={b.style} /> : null}</span>;
  };
  return (
    <div className={s.mirror} data-viz="doi-mirror">
      {rows.map(r => (
        <div key={r.strike} className={s.mirrorRow} data-strike={r.strike} data-atm={r.atm || undefined}
          title={`${fmtStrike(r.strike)} · change in OI: calls ${value(r.ce)} L · puts ${value(r.pe)} L`}>
          <span className={s.num}>{value(r.ce)}</span>
          {track(r.ce, 'CE')}
          <b>{fmtStrike(r.strike)}</b>
          {track(r.pe, 'PE')}
          <span className={s.num}>{value(r.pe)}</span>
        </div>
      ))}
      {/* T-1609: in a card the key is one short line (the whole key is its tooltip and in the drawer), never cut */}
      <div className={s.legend} title={`${MIRROR_KEY} · lakh units`}><span className={s.keyCe}>■ calls</span><span className={s.keyPe}>■ puts</span><span>{compact ? 'outward = added · ▨ inward = cut' : `${MIRROR_KEY} · lakh units`}</span></div>
    </div>
  );
}

// ── Q3 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function Q3View({ ctx }) {
  const { data, lotSize, frozen, config } = ctx;
  const chain = data.chain?.data || null;
  const picks = pickerContracts(chain, ctx.strike);
  const contract = ctx.strike || picks.find(c => c.atm && c.type === 'CE') || picks[0] || null;
  const oq = config?.option_quality || {};
  const leg = contract ? chainLeg(chain, contract.strike, contract.type) : null;
  const liq = contract ? liquidity(leg, { lotSize, maxSpreadPct: oq.max_bid_ask_spread_percent }) : null;
  const checks = contract ? liquidityChecks(leg, { lotSize, limits: config ? oq : null }) : null;
  const chainSt = cardState(data.chain, ctx);
  const name = contract ? `${fmtStrike(contract.strike)} ${contract.type}` : DASH;
  const loading = chainSt.kind === 'LOADING';
  const facts = [
    { label: 'Contract', value: name, sub: loading ? 'Loading option chain…' : !contract ? 'pick a contract' : liq ? `${ctx.symbol} · ${contract.atm ? 'ATM' : 'picked'}` : 'not in the loaded chain' },
    { label: 'Premium', value: liq?.ltp === null || !liq ? DASH : price(liq.ltp), sub: 'last traded' },
    { label: 'Spread', value: liq?.spreadPct === null || !liq ? DASH : `${liq.spreadPct}%`, sub: liq?.spread === null || !liq ? 'no bid/ask' : `₹${liq.spread.toFixed(2)} · ₹${liq.spreadLot?.toFixed(2) ?? 'n/a'}/lot` },
    { label: '1 lot', value: liq?.costLot === null || !liq ? DASH : `₹${Math.round(liq.costLot).toLocaleString('en-IN')}`, sub: isNum(lotSize) ? `premium × ${lotSize}` : 'lot size n/a' },
  ];
  return (
    <View ctx={ctx} glance={<IvSmile chain={chain} frozen={frozen.frozen} contract={contract} />} answer={<AnswerCard id="q3" ctx={ctx} facts={facts} drawers={['chain', 'pvo', 'optionChart']} query={data.chain} />} side={
      <MiCard name="iv" className={s.grow1} title={<span title={modelIvNote(chain?.iv_basis)}>{MODEL_IV_LABEL} ⓘ</span>} infoLabel="Model IV" tag={<Tag kind="MODEL" title={modelIvNote(chain?.iv_basis)} />}
        info={`${modelIvNote(chain?.iv_basis)} Per strike, calls and puts, from the loaded chain.`}>
        <IvSmile chain={chain} frozen={frozen.frozen} contract={contract} />
      </MiCard>}>
      <MiCard name="liquidity" className={s.grow1} title={`Liquidity and cost · ${name}`} st={chainSt} data={chain} staleAfter={ctx.staleAfter}
        info="Pick a call or put at ATM ±2 (a deep-linked strike is added). Bid and ask come from Kite market depth in the chain snapshot (options.py best bid/ask). Limits: risk.yaml option_quality (UNVALIDATED), read in lots the way the Orchestrator gate reads them; the gate re-reads the live quote at approval. Decision support only.">
        <div className={s.picker} role="group" aria-label="Contract" data-viz="picker">
          {picks.length ? picks.map(c => {
            const leg = chainLeg(chain, c.strike, c.type);
            return (
              <button key={`${c.strike}${c.type}`} type="button" className={s.chip} aria-pressed={contract?.strike === c.strike && contract?.type === c.type}
                title={leg ? `premium ${price(leg.lastPrice)}` : undefined} onClick={() => ctx.actions.setStrike({ strike: c.strike, type: c.type })}>
                {fmtStrike(c.strike)} {c.type}{c.atm ? ' · ATM' : ''}{c.linked ? ' · deep link' : ''}
              </button>
            );
          }) : <span className={s.mu}>Waiting for the option chain…</span>}
        </div>
        <LiquidityVisual checks={checks} chainSt={chainSt} oiChange={liq?.oiChange} baselineText={ctx.baselineText} configLoaded={Boolean(config)} />
      </MiCard>
      <MiCard name="quotes" className={s.tallOnly} title="Quotes · ATM ±2" st={chainSt} data={chain} staleAfter={ctx.staleAfter}
        info="Last price and bid/ask spread (% of the mid) per strike from the loaded chain snapshot.">
        <QuoteRows chain={chain} picked={contract} />
      </MiCard>
    </View>
  );
}

/** ATM ±2 quotes: premium and spread % for CE and PE per strike (from the loaded chain only). */
export function QuoteRows({ chain, picked }) {
  const rows = chain?.strikes || [];
  const i = rows.findIndex(r => r.strikePrice === chain?.atm_strike);
  const near = i < 0 ? [] : rows.slice(Math.max(0, i - 2), i + 3).slice().reverse();
  if (!near.length) return <p className={s.dim}>no ATM ±2 quotes in the loaded chain</p>;
  const sp = leg => { const q = liquidity(leg, {}); return q?.spreadPct === null || !q ? DASH : `${q.spreadPct}%`; };
  return (
    <table className={s.tbl} data-viz="quotes">
      <thead><tr><th className={s.n}>CE premium</th><th className={s.n}>CE spread</th><th className={s.k}>Strike</th><th className={s.n}>PE premium</th><th className={s.n}>PE spread</th></tr></thead>
      <tbody>{near.map(r => (
        <tr key={r.strikePrice} data-atm={r.strikePrice === chain.atm_strike ? 'true' : 'false'} data-picked={picked?.strike === r.strikePrice || undefined}>
          <td className={s.n}>{price(r.CE?.lastPrice)}</td><td className={s.n}>{sp(r.CE)}</td><td className={s.k}>{fmtStrike(r.strikePrice)}</td>
          <td className={s.n}>{price(r.PE?.lastPrice)}</td><td className={s.n}>{sp(r.PE)}</td>
        </tr>
      ))}</tbody>
    </table>
  );
}

/** Model IV per strike (CE and PE dots) over ATM ±10 with the ATM strike marked; MODEL, not NSE's chain IV. T-1534: the
 * y-axis is the window's smile (outliers sit on the edge as a caret), three round y ticks, three strike labels. */
export function IvSmile({ chain, frozen, contract }) {
  if (frozen) return <p className={s.act} data-viz="iv-smile">The volatility chart is unavailable while index prices are frozen.</p>;
  // T-2115 (cards as tall as their content): while the chain is read (it loads after OI, T-1439) the chart keeps its
  // frame, so the card is already its final height and nothing below it moves when the chain lands (CLS 0)
  if (!chain) return (
    <div className={s.smile} data-viz="iv-smile" aria-busy="true">
      <div className={s.smileHead}><span className={s.factValue}>{DASH}</span><span className={s.dim} role="status">Reading the option chain…</span></div>
      <div className={s.smileFrame}><span /><div className={s.smilePlot} /><span /><div className={s.smileX} /></div>
      <div className={s.legend}><span className={s.keyCe}>● calls</span><span className={s.keyPe}>● puts</span><span>model IV by strike</span></div>
    </div>
  );
  const m = ivSmileModel(chain);
  if (m.empty) return <p className={s.dim} data-viz="iv-smile">model IV not in the loaded chain</p>;
  const pct = v => `${fixed(v, 1)}%`;
  const at = t => `${axisPct(t, m.axis.lo, m.axis.hi)}%`;
  const dot = (p, side) => (p ? <i data-side={side} data-clip={p.clip || undefined} style={{ bottom: `${p.y}%` }}>{p.clip === 'top' ? '▲' : p.clip === 'bottom' ? '▼' : null}</i> : null);
  const far = m.outsideMax && m.outsideMax.v > m.axis.hi ? ` · ${pct(m.outsideMax.v)} at ${fmtStrike(m.outsideMax.strike)} not drawn` : '';
  return (
    <div className={s.smile} data-viz="iv-smile" data-clipped={m.clipped || undefined}>
      <div className={s.smileHead}><span className={s.factValue}>{isNum(m.atmIv) ? pct(m.atmIv) : DASH}</span>
        <span className={s.dim}>at ATM {fmtStrike(chain?.atm_strike)} · ATM ±10 strikes{m.clipped ? ` · ${m.clipped} outlier${m.clipped === 1 ? '' : 's'} on the edge` : ''}{far}</span></div>
      <div className={s.smileFrame}>
        <div className={s.smileY} aria-hidden="true">{m.axis.ticks.map(t => <span key={t} data-tick={t} style={{ bottom: at(t) }}>{fixed(t, m.axis.step < 1 ? 1 : 0)}%</span>)}</div>
        <div className={s.smilePlot} role="img" aria-label={`Model IV by strike, ATM ±10, from ${pct(m.lo)} to ${pct(m.hi)}`}>
          {m.axis.ticks.map(t => <b key={t} className={s.smileGrid} style={{ bottom: at(t) }} />)}
          {m.points.map(r => (
            <div key={r.strike} className={s.smileCol} data-strike={r.strike} data-atm={r.atm || undefined} data-picked={contract?.strike === r.strike || undefined}
              title={`${fmtStrike(r.strike)} · calls ${r.ce ? pct(r.ce.v) : DASH} · puts ${r.pe ? pct(r.pe.v) : DASH} (model)`}>
              {dot(r.ce, 'CE')}{dot(r.pe, 'PE')}
            </div>
          ))}
        </div>
        <span />
        <div className={s.smileX} aria-hidden="true">{m.xLabels.map(l => <span key={l.strike} data-atm={l.atm || undefined} style={{ left: `${l.x}%` }}>{fmtStrike(l.strike)}</span>)}</div>
      </div>
      <div className={s.legend}><span className={s.keyCe}>● calls</span><span className={s.keyPe}>● puts</span><span>model IV by strike</span></div>
    </div>
  );
}

// T-608 Liquidity and cost as visuals: one row per check (chip, meter against its configured limit, value, age), the
// bid/ask bar and the cost of one lot as a stacked bar. Built only from the loaded chain leg and the risk.yaml limits.
const CHIP_TONE = { PASS: 'ok', FAIL: 'crit', UNAVAILABLE: 'act' };
const VERDICT_TONE = { OK: 'ok', THIN: 'act', 'NO QUOTE': 'crit' };
const FAIL_NOTE = 'Misses the risk.yaml limit: the Orchestrator gate (risk_gate.py) counts it FAIL; the ideas liquidity card (liquidity.py) calls it THIN';

/** A 0..2×limit track with the limit at the middle; past 2×limit the fill stops at the end with a ›. */
function LimitMeter({ value, limit, kind, label }) {
  if (!isNum(value) || !isNum(limit) || limit <= 0) return <span className={s.meter} data-empty="true" aria-hidden="true" />;
  const pct = Math.min(100, (value / (2 * limit)) * 100);
  const good = kind === 'max' ? value <= limit : value >= limit;
  return (
    <span className={s.meter} role="img" aria-label={label}>
      <span className={s.meterBand} data-kind={kind} />
      <i className={s.meterFill} data-good={String(good)} style={{ width: `${Math.max(1, pct)}%` }} />
      <b className={s.meterLimit} />
      {value > 2 * limit ? <span className={s.meterMore}>›</span> : null}
    </span>
  );
}

function CheckRow({ name, check, unit, kind, value, age, ageTitle, meterLabel }) {
  return (
    <li className={s.check} data-check={name} data-status={check.status}>
      <span className={s.checkName}>{name}</span>
      <Pill tone={CHIP_TONE[check.status]} title={check.status === 'FAIL' ? FAIL_NOTE : check.reason || undefined}>{check.status === 'UNAVAILABLE' ? 'Not available' : check.status}</Pill>
      <LimitMeter value={check.value} limit={check.limit} kind={kind} label={meterLabel} />
      <span className={s.checkValue}>{check.status === 'UNAVAILABLE' ? `Not available: ${check.reason}` : value}</span>
      <span className={s.checkAge} title={ageTitle}>{isNum(check.limit) ? `limit ${kind === 'max' ? '≤' : '≥'} ${check.limit.toLocaleString('en-IN')}${unit === '%' ? '%' : ` ${unit}`}` : 'limit n/a'} · {age}</span>
    </li>
  );
}

export function LiquidityVisual({ checks, chainSt, oiChange, baselineText, configLoaded = true }) {
  if (!checks) return <p className={s.caveat}>Liquidity details are not available: this contract is missing from the loaded option chain.</p>;
  const { liq, lotSize, spread, volume, oi, verdict, cost } = checks;
  const ago = ageText(chainSt);
  const age = chainSt ? `${chainSt.kind === 'LIVE' ? 'LIVE' : chainSt.label}${ago ? ` ${ago}` : ''}` : 'age n/a';
  const twoSided = liq.bid !== null && liq.ask !== null && liq.bid > 0 && liq.ask >= liq.bid;
  const ltpAt = twoSided && liq.ltp !== null && liq.ask > liq.bid && liq.ltp >= liq.bid && liq.ltp <= liq.ask ? ((liq.ltp - liq.bid) / (liq.ask - liq.bid)) * 100 : null;
  const total = cost.atAsk !== null && cost.atLtp !== null && cost.atAsk > cost.atLtp ? cost.atAsk : cost.atLtp;
  return (
    <div className={s.liq} data-viz="liquidity">
      <p className={s.liqVerdict}>
        <span>On this snapshot</span>
        <Pill tone={VERDICT_TONE[verdict]} title="Computed here with the rules of orchestrator/ideas/liquidity.py (OK, THIN, NO QUOTE). Not a gate result.">{verdict}</Pill>
        <span className={s.dim}>chain {age} · Kite-derived{configLoaded ? '' : ' · limits not loaded'}</span>
      </p>
      <div className={s.bidAsk} data-viz="bid-ask">
        {twoSided ? <>
          <span className={s.num}>bid {price(liq.bid)}</span>
          <span className={s.bidAskBar} role="img" aria-label={`Bid ${price(liq.bid)}, ask ${price(liq.ask)}${liq.ltp !== null ? `, last ${price(liq.ltp)}` : ''}`}>
            {ltpAt !== null ? <b style={{ left: `${ltpAt}%` }} title={`last ${price(liq.ltp)}`} /> : null}
          </span>
          <span className={s.num}>ask {price(liq.ask)}</span>
          <span className={s.dim}>{liq.ltp !== null ? `last ${price(liq.ltp)}${ltpAt === null ? ' (outside bid/ask)' : ''}` : 'last n/a'}</span>
        </> : <span className={s.act}>Bid and ask are not available: {liq.bid === null || liq.ask === null ? 'no depth in this snapshot' : 'no two-sided bid/ask in this snapshot'}</span>}
      </div>
      <ul className={s.checks}>
        <CheckRow name="Spread" check={spread} unit="%" kind="max" age={age} ageTitle={chainSt?.title} meterLabel={`Spread ${spread.value}% of mid against a maximum of ${spread.limit}%`}
          value={liq.spread === null ? DASH : `₹${liq.spread.toFixed(2)} · ${spread.value}% of mid · ${liq.spreadLot === null ? '₹/lot n/a' : `₹${liq.spreadLot.toFixed(2)}/lot`}`} />
        <CheckRow name="Volume today" check={volume} unit="lots" kind="min" age={age} ageTitle={chainSt?.title} meterLabel={`Volume ${volume.value} lots against a minimum of ${volume.limit} lots`}
          value={`${lotsText(liq.volume, lotSize)} · ${lakhs(liq.volume)} units`} />
        <CheckRow name="Open interest" check={oi} unit="lots" kind="min" age={age} ageTitle={chainSt?.title} meterLabel={`Open interest ${oi.value} lots against a minimum of ${oi.limit} lots`}
          value={<span title={`Δ ${lakhs(oiChange, { sign: true })} ${baselineText}`}>{lotsText(liq.oi, lotSize)} · {lakhs(liq.oi)} units · Δ {lakhs(oiChange, { sign: true })}</span>} />
      </ul>
      <div className={s.cost} data-viz="cost">
        <span className={s.checkName}>Cost of 1 lot</span>
        {total ? (
          <span className={s.costBar} role="img" aria-label={`1 lot at the last price ₹${price(cost.atLtp)}${cost.askAbove ? `, plus ₹${price(cost.askAbove)} to buy at the ask` : ''}; charges and slippage are not in the payload`}>
            <i data-seg="ltp" style={{ width: `${(cost.atLtp / total) * 100}%` }} title={`premium × lot ${lotSize}: ₹${price(cost.atLtp)}`} />
            {cost.askAbove ? <i data-seg="ask" style={{ width: `${(cost.askAbove / total) * 100}%` }} title={`(ask − last) × lot: ₹${price(cost.askAbove)}`} /> : null}
          </span>
        ) : <span className={s.costBar} data-empty="true" aria-hidden="true" />}
        <span className={s.checkValue}>
          {cost.atLtp === null ? (liq.ltp === null ? 'Last price is not available' : 'Lot size was not reported') : `₹${price(cost.atLtp)} (premium × lot ${lotSize})`}
          {cost.askAbove ? ` · ₹${price(cost.atAsk)} at the ask (+₹${price(cost.askAbove)})` : ''}
        </span>
        <span className={s.checkAge} title={chainSt?.title}>Charges and slippage are not included in this snapshot · {age}</span>
      </div>
    </div>
  );
}

// ── Q5 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function Q5View({ ctx }) {
  const { data, walls, frozen, symbol } = ctx;
  // T-1402 (T-1394 2.1): the index price, its change, India VIX and the list of all indices are in the Market & status
  // panel only; this answer reads the shell's one copy of /api/market/indices for the day's range, open and breadth.
  const indices = indicesWithSourceTime(data.indices, symbol);   // T-2233: the card states the source time it has
  const idx = indices?.data || {};
  const row = (idx.indices || []).find(r => r?.symbol === symbol) || null;
  // Live 23 Oct: the "BANKNIFTY today" card drew NIFTY 50 breadth. The index feed has ONE breadth, counted over the NIFTY 50
  // constituents (insight_data/chain.py _build_indices), so it belongs to NIFTY only; another index says it is not served.
  const b = breadthFor(symbol, idx.breadth);
  const noBreadth = symbol === BREADTH_INDEX ? 'breadth not reported' : `${symbol} breadth: not in the index feed (its breadth counts NIFTY 50 stocks only)`;
  const st = cardState(indices, ctx);
  const gap = row && isNum(row.open) && isNum(row.previous_close) ? row.open - row.previous_close : null;
  const facts = [
    { label: 'Day range', value: row && isNum(row.low) && isNum(row.high) ? `${Math.round(row.high - row.low)} pts` : DASH, sub: row ? `${price(row.low)} – ${price(row.high)}` : DASH,
      title: frozen.frozen ? `index frozen since ${frozen.since || '15:15'}` : 'Low – high today; the price itself is in the Market panel' },
    { label: 'Gap at the open', value: isNum(gap) ? `${signed(Math.round(gap), 0)} pts` : DASH, sub: row && isNum(row.previous_close) ? `open vs previous close ${price(row.previous_close)}` : DASH },
    { label: 'Breadth', value: b ? `${b.advances ?? DASH} / ${b.declines ?? DASH}` : DASH, sub: b ? `up / down${isNum(b.constituents_quoted) ? ` of ${b.constituents_quoted}` : ''}` : symbol === BREADTH_INDEX ? DASH : noBreadth, title: b || symbol === BREADTH_INDEX ? 'NIFTY 50 advances / declines' : noBreadth },
  ];
  return (
    <View ctx={ctx} glance={<><RangeBar row={row} frozen={frozen.frozen} /><BreadthBar breadth={b} empty={noBreadth} /></>} answer={<AnswerCard id="q5" ctx={ctx} facts={facts} drawers={['indexChart']} query={indices}
      extra={<Link className={s.toolBtn} href="/chart">↗ Open in Live chart</Link>} />} side={
      <MiCard name="range" className={s.grow1} title={`${symbol} today`} st={st} data={idx} staleAfter={ctx.staleAfter}
        info={<>Open / high / low today: {row ? `${price(row.open)} / ${price(row.high)} / ${price(row.low)}` : DASH}. Previous session high and low are not available; close: {row ? price(row.previous_close) : DASH} (the index feed supplies the close only). Futures prices and basis are not in this feed. An index has no traded volume, so VWAP does not apply; futures VWAP comes later. Today&apos;s events are listed on the Desk.{walls?.put && walls?.call ? ` Largest OI strikes ${fmtStrike(walls.put.strike)} and ${fmtStrike(walls.call.strike)}.` : ''}</>}>
        <RangeBar row={row} frozen={frozen.frozen} />
        <BreadthBar breadth={b} empty={noBreadth} />
      </MiCard>}>
      <MiCard name="session" title={`${symbol} spot through the day`} st={cardState(data.oi, ctx)} data={data.oi?.data} staleAfter={ctx.staleAfter} className={s.grow1}
        info="Spot at each recorded OI snapshot of today's session, from the OI payload already loaded. The candle chart opens from the Index chart button.">
        <SpotTimeline points={sessionPoints(data.oi?.data?.timeline, data.oi?.data?.expiry || null)} />
      </MiCard>
    </View>
  );
}

/** Spot at each recorded snapshot of the session as one line, with the first / last time and the low / high of the line. */
export function SpotTimeline({ points }) {
  const pts = points.filter(p => isNum(p.spot));
  if (pts.length < 2) return <p className={s.dim}>fewer than two snapshots today</p>;
  const lo = Math.min(...pts.map(p => p.spot)), hi = Math.max(...pts.map(p => p.spot)), span = hi - lo || 1;
  const d = pts.map((p, i) => `${i ? 'L' : 'M'} ${((i / (pts.length - 1)) * 100).toFixed(2)} ${(100 - ((p.spot - lo) / span) * 100).toFixed(2)}`).join(' ');
  return (
    <div className={s.timeline} data-viz="spot-timeline">
      <div className={s.doiScale}><span>{price(hi)}</span><span>{price(lo)}</span></div>
      {/* drawn from the OI payload already loaded: no chart library, no candle request (charts open only in drawers) */}
      <div className={s.timelinePlot} role="img" aria-label={`Spot from ${price(pts[0].spot)} at ${pts[0].time} to ${price(pts.at(-1).spot)} at ${pts.at(-1).time}`}>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path d={d} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" /></svg>
      </div>
      <div className={s.rangeAxis}><span>{pts[0].time}</span><span>{pts.length} snapshots</span><span>{pts.at(-1).time}</span></div>
    </div>
  );
}

/** Day range low → high with spot, open and the previous close marked (clamped to the bar). */
export function RangeBar({ row, frozen }) {
  if (!row || !isNum(row.low) || !isNum(row.high) || row.high <= row.low) return <p className={s.dim}>day range not reported</p>;
  const at = v => clamp(((v - row.low) / (row.high - row.low)) * 100, 0, 100);
  return (
    <div className={s.range} data-viz="day-range">
      <span className={s.rangeTrack} role="img" aria-label={`Spot ${price(row.last)} in the day range ${price(row.low)} to ${price(row.high)}`}>
        {isNum(row.previous_close) ? <b data-mark="prev" style={{ left: `${at(row.previous_close)}%` }} title={`previous close ${price(row.previous_close)}`} /> : null}
        {isNum(row.open) ? <b data-mark="open" style={{ left: `${at(row.open)}%` }} title={`open ${price(row.open)}`} /> : null}
        {isNum(row.last) ? <i data-mark="spot" data-frozen={frozen || undefined} style={{ left: `${at(row.last)}%` }} title={`spot ${price(row.last)}`} /> : null}
      </span>
      <div className={s.rangeAxis}><span>L {price(row.low)}</span><span>▼ spot · ┃ open · ┆ prev close</span><span>H {price(row.high)}</span></div>
    </div>
  );
}

/** The index whose constituents the feed's one breadth counts (insight_data/chain.py: NIFTY 50). */
export const BREADTH_INDEX = 'NIFTY';
export const breadthFor = (symbol, breadth) => (symbol === BREADTH_INDEX ? breadth || null : null);

export function BreadthBar({ breadth, empty = 'breadth not reported' }) {
  const a = breadth?.advances, d = breadth?.declines;
  if (!isNum(a) || !isNum(d) || a + d === 0) return <p className={s.dim} data-viz="breadth-none">{empty}</p>;
  return (
    <div className={s.range} data-viz="breadth">
      <span className={s.shareBar} role="img" aria-label={`${a} up, ${d} down`}><i data-side="PE" style={{ width: `${(a / (a + d)) * 100}%` }} /><i data-side="CE" style={{ width: `${(d / (a + d)) * 100}%` }} /></span>
      <div className={s.rangeAxis}><span>▲ {a} up</span><span>NIFTY 50 breadth</span><span>{d} down ▼</span></div>
    </div>
  );
}

// T-1432: the band label of one rule row ("NEUTRAL", "HIGH · UNCALIBRATED"); the table keeps it on one line (ellipsis + title).
const bandText = r => (r.signal?.score_band ? `${r.signal.score_band}${r.signal.score_band === 'NEUTRAL' ? '' : ` · ${UNCALIBRATED}`}` : DASH);

// ── Reference (T-895: "What do the rules read?" merged here) ────────────────────────────────────────────────────────────
export function RefView({ ctx }) {
  const { entry, data } = ctx;
  const d = data.decision?.data || {};
  const rows = [...(entry?.strikes_matrix || [])].sort((a, b) => b.strike - a.strike);
  const met = rows.filter(r => r?.signal?.action && r.signal.action !== 'NEUTRAL');
  const cut = entry?.cutoffs || {}, dcut = d.cutoffs || {};
  const decSt = cardState(data.decision, ctx);
  const facts = [
    { label: 'Rules met', value: `${met.length} / ${rows.length}`, sub: CODES.UNVALIDATED, title: 'ATM ±2 strikes showing a rule pattern; no rule here has a measured edge' },
    { label: 'Agreement', value: isNum(d.agreement_index) ? `${Math.round(d.agreement_index)} / 100` : DASH, sub: 'not a probability', title: `Rule agreement index: ${d.agreement_note || AGREEMENT_NOTE}` },
    { label: 'Confluence', value: isNum(d.confluence_score) ? fixed(d.confluence_score, 1) : DASH, sub: UNCALIBRATED, title: 'Corridor confluence (uncalibrated) / 100' },
    { label: 'Window', value: /\d\d:\d\d/.exec(ctx.windowText || '')?.[0] || DASH, sub: `Δ ${ctx.windowText}` },
  ];
  // T-895 (lead review): a direction from an unmeasured, UNCALIBRATED score is never shown as a large value: a 12 px chip
  const lean = d.direction && d.direction !== 'NEUTRAL' ? `score leans ${String(d.direction).toLowerCase()} · ${CODES.NOT_MEASURED}` : `score neutral · ${CODES.NOT_MEASURED}`;
  const leanChip = (
    <span className={s.weak} data-direction title={`Direction ${d.direction || DASH} (${UNCALIBRATED} ≥ ${dcut.direction_bullish_at_least ?? 60} / ≤ ${dcut.direction_bearish_at_most ?? 40}) · ${d.operational_state || DASH} · ${d.regime_title || ''}. No measured edge.`}>{lean}</span>
  );
  const weights = d.factor_notes?.weights_pct || {};
  return (
    <View ctx={ctx} glance={<ScaleRows rows={[['score', isNum(d.confluence_score) ? d.confluence_score : null, [dcut.direction_bullish_at_least ?? 60, dcut.direction_bearish_at_most ?? 40]]]} lo={0} hi={100} format={v => fixed(v, 1)} />} answer={<AnswerCard id="ref" ctx={ctx} facts={facts} chips={leanChip} noDelta drawers={['matrix', 'confluence']} query={data.atm} />} side={
      <MiCard name="cutoffs" testid="mi-rule-cutoffs" className={s.grow1} title="Cut-offs" st={cardState(data.atm, ctx)} data={entry || data.atm?.data} staleAfter={ctx.staleAfter}
        info={<>Cut-offs {UNCALIBRATED}: rule score ≥ {cut.rule_score_min ?? 65} (≤ {100 - (cut.rule_score_min ?? 65)}), or ≥ {cut.short_buildup_score_min ?? 55} for a short build-up pattern; band HIGH ≥ {cut.band_high_at_least ?? 85}, MEDIUM ≥ {cut.band_medium_at_least ?? 70}; direction ≥ {dcut.direction_bullish_at_least ?? 60} / ≤ {dcut.direction_bearish_at_most ?? 40}; PCR votes ≥ {fixed(dcut.pcr_bullish_above ?? PCR_BAND.bullishAbove, 2)} / ≤ {fixed(dcut.pcr_bearish_below ?? PCR_BAND.bearishBelow, 2)}. No primary source; nothing fitted to outcomes.</>}>
        <div className={s.cutList} data-viz="cutoffs">
          <span className={s.side}><span className={s.weak}>{UNCALIBRATED}</span> rule ≥ {cut.rule_score_min ?? 65} · short ≥ {cut.short_buildup_score_min ?? 55}</span>
          <ScaleRows rows={[['score', null, [cut.rule_score_min ?? 65, 100 - (cut.rule_score_min ?? 65), cut.short_buildup_score_min ?? 55]]]} lo={0} hi={100} format={v => v} />
          <span className={s.side}>Band HIGH ≥ {cut.band_high_at_least ?? 85} · MEDIUM ≥ {cut.band_medium_at_least ?? 70}</span>
          <ScaleRows rows={[['band', null, [cut.band_high_at_least ?? 85, cut.band_medium_at_least ?? 70]]]} lo={0} hi={100} format={v => v} />
          <span className={s.side}>Direction ≥ {dcut.direction_bullish_at_least ?? 60} / ≤ {dcut.direction_bearish_at_most ?? 40} · now {isNum(d.confluence_score) ? fixed(d.confluence_score, 1) : DASH}</span>
          <ScaleRows rows={[['score', isNum(d.confluence_score) ? d.confluence_score : null, [dcut.direction_bullish_at_least ?? 60, dcut.direction_bearish_at_most ?? 40]]]} lo={0} hi={100} format={v => fixed(v, 1)} />
          <span className={s.side}>PCR votes ≥ {fixed(dcut.pcr_bullish_above ?? PCR_BAND.bullishAbove, 2)} / ≤ {fixed(dcut.pcr_bearish_below ?? PCR_BAND.bearishBelow, 2)}</span>
          <ScaleRows rows={[['PCR', null, [dcut.pcr_bullish_above ?? PCR_BAND.bullishAbove, dcut.pcr_bearish_below ?? PCR_BAND.bearishBelow]]]} lo={0.5} hi={1.5} marks={[1]} format={v => fixed(v, 2)} />
        </div>
      </MiCard>}>
      <MiCard name="rules" className={s.grow1} title="Rule readings · ATM ±2" st={cardState(data.atm, ctx)} data={entry || data.atm?.data} staleAfter={ctx.staleAfter}
        info={`${SCORE_NOTE} No rule here has a measured edge. A rule match is a condition, not a forecast.${entry?.top_recommendation?.label ? ` Top rule match: ${entry.top_recommendation.strike || ''} (${entry.top_recommendation.label}).` : ''}`}>
        <div className={`${s.tblWrap} ${s.fillTable} ${s.ruleTable}`}>
          <table className={s.tbl} data-viz="rules">
            <colgroup><col style={{ width: '24%' }} /><col style={{ width: '32%' }} /><col style={{ width: '18%' }} /><col style={{ width: '26%' }} /></colgroup>
            <thead><tr><th>Strike</th><th>Reading</th><th className={s.n}>Score</th><th>Band</th></tr></thead>
            <tbody>
              {rows.length ? rows.map(r => {
                const hit = r.signal?.action && r.signal.action !== 'NEUTRAL';
                return (
                  <tr key={r.strike} title={`${hit ? `${RULE_MATCH}: ${patternText(r.signal, fmtStrike(r.strike))}` : 'No rule met'} · ${r.signal?.reason || DASH}`}>
                    <td title={`${fmtStrike(r.strike)}${r.step_tag ? ` ${r.step_tag}` : ''}`}>{fmtStrike(r.strike)}{r.step_tag ? <span className={s.dim}> {r.step_tag}</span> : null}</td>
                    <td title={hit ? patternName(r.signal.action) : 'No rule met'}>{hit ? patternName(r.signal.action) : 'No rule met'}</td>
                    <td className={s.n} title={isNum(r.signal?.tqs_score) ? `score ${r.signal.tqs_score} of 100` : undefined}>{isNum(r.signal?.tqs_score) ? `${r.signal.tqs_score} /100` : DASH}</td>
                    <td title={bandText(r)}>{bandText(r)}</td>
                  </tr>
                );
              }) : <tr><td colSpan={4} className={s.mu}>No rule readings yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </MiCard>
      <MiCard name="more" title="Reference folds" st={decSt} data={d} staleAfter={ctx.staleAfter}
      info={`Kept for comparison, not used in the session. MarketMind never trades. Radar weights (uncalibrated): ${Object.keys(weights).length ? Object.entries(weights).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ') : DASH}. Factor scores: ${d.factors ? Object.entries(d.factors).map(([k, v]) => `${k.replace(/_score$/, '').replace(/_/g, ' ')} ${isNum(v) ? v : 'not scored'}`).join(' · ') : DASH}. The rule agreement index is a different number from the flow agreement index.`}>
        <p className={s.caveat}>Paper outcomes by rule and gate: <Link href="/paper-ledger">Open paper ledger</Link></p>
        <details className={s.details} data-fold title={`from ${OLD_TAB.signals}`}>
          <summary>Radar score breakdown (reference, {UNCALIBRATED})</summary>
          <p className={s.caveat}>No strategy suggestion is shown here. MarketMind&apos;s ideas are long options only.</p>
          <SignalBlock symbol={ctx.symbol} sig={data.decision?.data} error={data.decision?.error} loading={data.decision?.loading}
            spot={data.oi?.data?.spot_price ?? data.decision?.data?.spot_price} session={ctx.session} now={ctx.now} />
        </details>
        <details className={s.details} data-fold title={`from ${OLD_TAB['smart-money']}`}>
          <summary>OI-change premium flow ({UNCALIBRATED})</summary>
          <p className={s.caveat}>Flow agreement index {isNum(data.smartMoney?.data?.agreement_index) ? `${Math.round(data.smartMoney.data.agreement_index)} / 100` : DASH}: not a probability.</p>
          <SmartMoneyBlock symbol={ctx.symbol} sm={data.smartMoney?.data} error={data.smartMoney?.error} loading={data.smartMoney?.loading} oiData={data.oi?.data} session={ctx.session} now={ctx.now} />
        </details>
      </MiCard>
    </View>
  );
}

export const QUESTION_VIEWS = { q1: Q1View, q2: Q2View, q3: Q3View, q4: RefView, q5: Q5View, ref: RefView };

/** T-1534: one side's build-up in plain words ("4 adding, 1 cutting"); the classes and strikes are in the title. */
export function AddCutCounts({ side }) {
  const words = addCutWords(side);
  if (words === 'none') return <span className={s.dim}>none</span>;
  const title = BUILDUP_ORDER.filter(k => side[k].length).map(k => `${BUILDUP_WORD[k]}: ${side[k].length} (${side[k].map(fmtStrike).join(', ')})`).join('; ');
  return <span className={s.glyphCount} title={title} data-addcut>{words}</span>;
}
