'use client';
import { useState } from 'react';
import Link from 'next/link';
import s from './MarketInsightV2.module.css';
import { AnswerCard, Card, DrawerLauncher, Kv, Pill, Seg, StateLine, Term } from './parts';
import { TEACH } from './teach';
import {
  QUESTIONS, answerQ1, answerQ2, answerQ3, answerQ4, answerQ5, buildupCounts, cardState, chainLeg, countsWords,
  ageText, liquidity, liquidityChecks, lotsText, pickerContracts, wallInTheWay,
} from './model';
import { SOURCE_PANELS } from '../source-panels';
import TickerBar from '../TickerBar';
import { SmartMoneyBlock } from '../SmartMoneyTab';
import { SignalBlock } from '../SignalRadarTab';
import { visibleStrikes } from '../OiAnalyticsTab';
import { BuildupPill } from '../ui';
import { DASH, enumLabel, fixed, isNum, lakhs, price, rupees, signed, strike as fmtStrike } from '../lib/format';
import { formatOiLakh } from './oi-format';
import { AGREEMENT_NOTE, MODEL_IV_LABEL, PCR_BAND, RULE_MATCH, SCORE_NOTE, UNCALIBRATED, modelIvNote, patternText } from '../lib/labels';

// T-392.3 / T-392.4: five questions plus Reference. Each opens with a factual answer card, then the detail panels taken
// from the old tabs (labelled "from <old tab>"), then on-demand chart drawers. Every field of the T-387 checklist sits
// in one of these places (tests/market-insight-fields.test.jsx, LOCATIONS).

export const OLD_TAB = Object.fromEntries(SOURCE_PANELS);   // id -> source panel label for field provenance
const qTitle = id => QUESTIONS.find(q => q.id === id)?.title;

// T-898 (audit M18): the meta line names the answer's own baseline. Chain answers (q1, q3, q5) compare with the previous
// session; the ATM ±2 build-up and the rule readings (q2, q4, ref) are measured since the first snapshot of the same day.
const SAME_DAY = new Set(['q2', 'q4', 'ref']);

function Answer({ id, ctx, lead }) {
  const st = cardState(ctx.mainQuery?.(id), ctx);
  const delta = SAME_DAY.has(id) ? (ctx.windowText || 'since the first snapshot of the session') : ctx.baselineText;
  return (
    <AnswerCard title={qTitle(id)} lead={lead} teach={TEACH[id]} learn={ctx.learn} whyOpen={ctx.aWhy} onWhy={ctx.actions.toggleAWhy}
      onTerm={ctx.actions.openTerm} tour={ctx.tourTarget === 'answer'}
      meta={<>{ctx.symbol} · <StateLine st={st} /> · Δ {delta} · <Term id="kite" onOpen={ctx.actions.openTerm}>Kite-derived</Term></>} />
  );
}

function Launchers({ ctx, ids, extra }) {
  return (
    <div className={ctx.tourTarget === 'drawers' ? s.tourTarget : undefined} data-tour="drawers" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      {ids.map(id => <DrawerLauncher key={id} id={id} onOpen={ctx.actions.openDrawer} />)}
      {extra}
    </div>
  );
}

// ── Q1 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function OiButterfly({ctx}) {
  const oi = ctx.data.oi?.data || {};
  const rows = visibleStrikes(oi.strike_comparison, oi.atm_strike, 4);
  const max = Math.max(1, ...rows.flatMap(r => [r.ce_oi, r.pe_oi]).filter(isNum));
  const width = value => isNum(value) ? `${Math.max(1, Number(value) / max * 100)}%` : '0%';
  // T-608: at ~30% of the row the values no longer fit beside the bars, so each bar carries them on hover (title).
  const tip = (side, value) => `${fmtStrike(value.strike)} ${side} OI ${formatOiLakh(value.oi)} L units (${lotsText(value.oi, ctx.lotSize)}) · Kite-derived`;
  return (
    <div className={s.butterfly} role="img" aria-label="Open interest butterfly chart: calls left, puts right, strike in the middle">
      <div className={s.butterflyHead}><span>CALL OI</span><span>STRIKE</span><span>PUT OI</span></div>
      {rows.map(row => <div className={s.butterflyRow} key={row.strike} data-atm={row.is_atm || undefined} data-strike={row.strike}>
        <span className={s.butterflyCe} data-side="CE" title={tip('CE', { strike: row.strike, oi: row.ce_oi })}><i style={{width: width(row.ce_oi)}} /></span>
        <b>{fmtStrike(row.strike)}{row.is_atm ? <small> ATM</small> : ''}</b>
        <span className={s.butterflyPe} data-side="PE" title={tip('PE', { strike: row.strike, oi: row.pe_oi })}><i style={{width: width(row.pe_oi)}} /></span>
      </div>)}
      {!rows.length && <p className={s.caveat}>Open interest by strike is UNAVAILABLE in the current payload.</p>}
      <small className={s.butterflyLegend}>CE ← OI units → PE · recorded ATM ±4 · hover a bar for its value · {oi.change_basis || ctx.baselineText}</small>
    </div>
  );
}

export function Q1View({ ctx }) {
  const [range, setRange] = useState(4);
  const oi = ctx.data.oi?.data || {};
  const { walls, lotSize } = ctx;
  const rows = visibleStrikes(oi.strike_comparison, oi.atm_strike, range);
  const max = Math.max(1, ...rows.flatMap(r => [r.ce_oi, r.pe_oi]).filter(isNum));
  const w = v => (isNum(v) ? { '--w': `${Math.round((v / max) * 100)}%` } : undefined);
  const change = oi.change_basis || ctx.baselineText;
  const side = (x, name) => (x ? `${fmtStrike(x.strike)} · ${lakhs(x.oi)} (${lotsText(x.oi, lotSize)}) · runner-up ${fmtStrike(x.runnerUp)} · margin ${x.margin ?? DASH}%${x.weak ? ' · WEAK' : ''}` : `${name}: not reported`);
  return (
    <>
      <Answer id="q1" ctx={ctx} lead={answerQ1(walls, oi)} />
      <details className={s.tableFold} open>
        <summary>Table · open interest by strike (ATM ±{range})</summary>
        <Card title="Open interest by strike · recorded ATM ±20 window · L units and lots" from={`${OLD_TAB['oi-analytics']}, ${OLD_TAB.chain}`}
        actions={<Seg label="Strike window" value={range} onChange={setRange} options={[[4, 'ATM ±4'], [10, '±10'], [20, '±20']]} />}>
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
        <p className={s.caveat}>Shading is proportional to OI; no chart is drawn. ΔOI {change}. Lots = units ÷ {lotSize ?? 'lot size (not reported)'}.</p>
        </Card>
      </details>
      <Card title="Largest OI per side" from={`${OLD_TAB['smart-money']}, ${OLD_TAB['oi-analytics']}`}>
        <Kv rows={[
          ['Largest put OI', side(walls?.put, 'put')], ['Largest call OI', side(walls?.call, 'call'), walls?.call?.weak ? 'act' : undefined],
          ['Distance from spot (pts)', ctx.frozen.frozen ? 'UNAVAILABLE (spot frozen)' : `${walls?.put?.distance === null || !walls?.put ? DASH : signed(walls.put.distance, 1)} / ${walls?.call?.distance === null || !walls?.call ? DASH : signed(walls.call.distance, 1)}`],
          ['Range between them', isNum(walls?.rangePts) ? `${walls.rangePts} pts` : DASH],
          ['Max pain', isNum(oi.max_pain) ? `${fmtStrike(oi.max_pain)} · descriptive only` : DASH],
          ['ATM straddle', oi.straddle ? `${rupees(oi.straddle.combined_premium, 1)} · decay ${fixed(oi.straddle.decay_pct, 1)}% · ${enumLabel(oi.straddle.status)}` : DASH],
          ['Movement through the day', 'UNAVAILABLE (migration velocity not computed)'],
        ]} />
        <p className={s.caveat}>{walls?.caveat || 'No evidence that the largest-OI strike acts as support or resistance.'} Max pain: the strike where the summed intrinsic value of all open options at expiry is smallest; no evidence it attracts price.</p>
      </Card>
      <Launchers ctx={ctx} ids={['oi']} />
    </>
  );
}

// ── Q2 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function Q2View({ ctx }) {
  const { entry, data, lotSize } = ctx;
  const rows = [...(entry?.strikes_matrix || [])].sort((a, b) => a.strike - b.strike);
  const counts = buildupCounts(entry);
  const oi = data.oi?.data || {};
  const pressure = oi.pressure;
  const atmRow = rows.find(r => r.strike === entry?.atm_strike);
  return (
    <>
      <Answer id="q2" ctx={ctx} lead={answerQ2(counts, ctx.windowText)} />
      <Card title={`Build-up near the money · ATM ±2 · ${ctx.windowText}`} from={`${OLD_TAB['atm-signals']}, ${OLD_TAB.chain}`}>
        <div className={s.tblWrap}>
          <table className={s.tbl}>
            {/* T-608: OI with its Δ and lots in one cell, LTP with its class in one cell (7 columns instead of 11), so it never scrolls sideways */}
            <thead><tr><th className={s.n}>CE OI · ΔOI · lots</th><th>CE LTP · class</th><th className={s.k}>Strike</th>
              <th>PE LTP · class</th><th className={s.n}>PE OI · ΔOI · lots</th><th className={s.n}>Strike PCR</th></tr></thead>
            <tbody>
              {rows.length ? rows.map(r => (
                <tr key={r.strike} data-atm={r.strike === entry?.atm_strike ? 'true' : 'false'}>
                  <td className={s.n}>{r.call?.oi_formatted || lakhs(r.call?.oi)} <span className={s.dim}>Δ {r.call?.oi_chg_formatted || DASH}</span><br /><span className={s.dim}>{lotsText(r.call?.oi, lotSize)}</span></td>
                  <td><span className={s.num}>{rupees(r.call?.ltp, 1)}</span><br /><BuildupPill value={r.call?.buildup} side="CE" /></td>
                  <td className={s.k}>{fmtStrike(r.strike)}{r.step_tag ? <><br /><span className={s.dim}>{r.step_tag}</span></> : null}</td>
                  <td><span className={s.num}>{rupees(r.put?.ltp, 1)}</span><br /><BuildupPill value={r.put?.buildup} side="PE" /></td>
                  <td className={s.n}>{r.put?.oi_formatted || lakhs(r.put?.oi)} <span className={s.dim}>Δ {r.put?.oi_chg_formatted || DASH}</span><br /><span className={s.dim}>{lotsText(r.put?.oi, lotSize)}</span></td>
                  <td className={s.n}>{fixed(r.strike_pcr, 2)}</td>
                </tr>
              )) : <tr><td colSpan={6} className={s.mu}>No ATM ±2 rows for {ctx.symbol} yet{entry?.reason ? `: ${entry.reason}` : ''}.</td></tr>}
            </tbody>
          </table>
        </div>
        <p className={s.caveat}>Counts: calls {countsWords(counts.ce)}; puts {countsWords(counts.pe)}. Strike PCR = put OI ÷ call OI at that one strike. ΔOI and classes {ctx.windowText} (first recorded snapshot of the day). Build-up = the service&apos;s price-vs-OI quadrant: consistent with, not proof of, who traded.</p>
      </Card>
      <div className={s.two}>
        <Card title="OI-change premium flow" from={OLD_TAB['smart-money']}>
          <SmartMoneyBlock symbol={ctx.symbol} sm={data.smartMoney?.data} error={data.smartMoney?.error} loading={data.smartMoney?.loading} oiData={oi} session={ctx.session} now={ctx.now} />
        </Card>
        <Card title="Share of open OI" from={`${OLD_TAB['oi-analytics']}, ${OLD_TAB['atm-signals']}`}>
          <Kv rows={[
            ['OI share (recorded ATM ±20 window)', pressure ? `calls ${pressure.call_writer_pressure_pct} % · puts ${pressure.put_writer_pressure_pct} %` : DASH],
            ['Strike PCR at ATM', isNum(atmRow?.strike_pcr) ? fixed(atmRow.strike_pcr, 2) : DASH],
            ['Flow agreement index', isNum(data.smartMoney?.data?.agreement_index) ? `${Math.round(data.smartMoney.data.agreement_index)} / 100 · not a probability` : DASH],
          ]} />
          <p className={s.caveat}>Share of open OI; OI does not show who wrote or holds a contract. {AGREEMENT_NOTE}</p>
        </Card>
      </div>
      <Launchers ctx={ctx} ids={['lab', 'smartOi']} />
    </>
  );
}

// ── Q3 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function Q3View({ ctx }) {
  const { data, lotSize, walls, frozen, expiry, config } = ctx;
  const chain = data.chain?.data || null;
  const picks = pickerContracts(chain, ctx.strike);
  const contract = ctx.strike || picks.find(c => c.atm && c.type === 'CE') || picks[0] || null;
  const oq = config?.option_quality || {};
  const leg = contract ? chainLeg(chain, contract.strike, contract.type) : null;
  const liq = contract ? liquidity(leg, { lotSize, maxSpreadPct: oq.max_bid_ask_spread_percent }) : null;
  const checks = contract ? liquidityChecks(leg, { lotSize, limits: config ? oq : null }) : null;
  const way = wallInTheWay(walls, contract);
  const chainSt = cardState(data.chain, ctx);
  const expiryNote = expiry.known ? `${expiry.label}${expiry.sessionsLeft !== null ? ` · ${expiry.sessionsLeft} trading sessions incl. today` : ''}${expiry.isExpiryDay ? ' · expiry day: IV and theta unstable (under 1 day to the settlement instant)' : ''}` : 'UNAVAILABLE';
  return (
    <>
      <Answer id="q3" ctx={ctx} lead={chainSt.kind === 'LOADING' ? 'Loading option chain…' : answerQ3(ctx.symbol, contract, liq)} />
      <Card title="Pick a contract · ATM ±2 (a deep-linked strike is added)" from={`${OLD_TAB.chain}, ${OLD_TAB['price-vs-oi']}`}>
        <StateLine st={chainSt} />
        <div className={s.picker} role="group" aria-label="Contract">
          {picks.length ? picks.map(c => (
            <button key={`${c.strike}${c.type}`} type="button" className={s.chip} aria-pressed={contract?.strike === c.strike && contract?.type === c.type}
              onClick={() => ctx.actions.setStrike({ strike: c.strike, type: c.type })}>{fmtStrike(c.strike)} {c.type}{c.atm ? ' · ATM' : ''}{c.linked ? ' · deep link' : ''}</button>
          )) : <span className={s.mu}>Waiting for the option chain…</span>}
        </div>
      </Card>
      <Card title={`Liquidity and cost · ${contract ? `${fmtStrike(contract.strike)} ${contract.type}` : DASH}`} from={OLD_TAB.chain}>
        <LiquidityVisual checks={checks} chainSt={chainSt} oiChange={liq?.oiChange} baselineText={ctx.baselineText} configLoaded={Boolean(config)} />
        <Kv rows={[
          // T-898 (audit M31): a model value on spot with no dividend; the tooltip says NSE's chain IV uses another rate
          [`${MODEL_IV_LABEL} ⓘ`, frozen.frozen ? 'UNAVAILABLE after the index freeze (spot frozen)' : liq && isNum(liq.iv) ? `${fixed(liq.iv, 1)}% · percentile n/a until 20 sessions (T-320)` : DASH, frozen.frozen ? 'act' : undefined, modelIvNote(chain?.iv_basis)],
          ['Delta / theta per lot (model)', 'UNAVAILABLE: the Insight feed carries no per-strike delta or theta'],
          ['Lots the Kite cash allows', 'UNAVAILABLE on this page (sizing facts live on the desk, T-882)'],
          [`Largest ${contract?.type === 'PE' ? 'put' : 'call'} OI`, !way ? DASH
            : `${fmtStrike(way.strike)}${way.weak ? ' (WEAK)' : ''} · ${Math.abs(way.pts)} pts ${(way.type === 'CE') === way.ahead ? 'above' : 'below'} the strike`],
          ['Expiry', expiryNote],
        ]} />
        <p className={s.caveat}>Bid and ask come from Kite market depth in the chain snapshot (options.py best bid/ask). Limits: risk.yaml option_quality (UNVALIDATED), read in lots the way the Orchestrator gate reads them; the gate re-reads the live quote at approval. Decision support only.</p>
      </Card>
      <Launchers ctx={ctx} ids={['chain', 'pvo', 'optionChart']} />
    </>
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
      <Pill tone={CHIP_TONE[check.status]} title={check.status === 'FAIL' ? FAIL_NOTE : check.reason || undefined}>{check.status}</Pill>
      <LimitMeter value={check.value} limit={check.limit} kind={kind} label={meterLabel} />
      <span className={s.checkValue}>{check.status === 'UNAVAILABLE' ? `UNAVAILABLE: ${check.reason}` : value}</span>
      <span className={s.checkAge} title={ageTitle}>{isNum(check.limit) ? `limit ${kind === 'max' ? '≤' : '≥'} ${check.limit.toLocaleString('en-IN')}${unit === '%' ? '%' : ` ${unit}`}` : 'limit n/a'} · {age}</span>
    </li>
  );
}

export function LiquidityVisual({ checks, chainSt, oiChange, baselineText, configLoaded = true }) {
  if (!checks) return <p className={s.caveat}>Liquidity UNAVAILABLE: the contract is not in the loaded option chain.</p>;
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
        </> : <span className={s.act}>Bid / ask UNAVAILABLE: {liq.bid === null || liq.ask === null ? 'no depth in this snapshot' : 'no two-sided bid/ask in this snapshot'}</span>}
      </div>
      <ul className={s.checks}>
        <CheckRow name="Spread" check={spread} unit="%" kind="max" age={age} ageTitle={chainSt?.title} meterLabel={`Spread ${spread.value}% of mid against a maximum of ${spread.limit}%`}
          value={liq.spread === null ? DASH : `₹${liq.spread.toFixed(2)} · ${spread.value}% of mid · ${liq.spreadLot === null ? '₹/lot n/a' : `₹${liq.spreadLot.toFixed(2)}/lot`}`} />
        <CheckRow name="Volume today" check={volume} unit="lots" kind="min" age={age} ageTitle={chainSt?.title} meterLabel={`Volume ${volume.value} lots against a minimum of ${volume.limit} lots`}
          value={`${lotsText(liq.volume, lotSize)} · ${lakhs(liq.volume)} units`} />
        <CheckRow name="Open interest" check={oi} unit="lots" kind="min" age={age} ageTitle={chainSt?.title} meterLabel={`Open interest ${oi.value} lots against a minimum of ${oi.limit} lots`}
          value={`${lotsText(liq.oi, lotSize)} · ${lakhs(liq.oi)} units · Δ ${lakhs(oiChange, { sign: true })} ${baselineText}`} />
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
          {cost.atLtp === null ? `UNAVAILABLE: ${liq.ltp === null ? 'no last price' : 'lot size not reported'}` : `₹${price(cost.atLtp)} (premium × lot ${lotSize})`}
          {cost.askAbove ? ` · ₹${price(cost.atAsk)} at the ask (+₹${price(cost.askAbove)})` : ''}
        </span>
        <span className={s.checkAge} title={chainSt?.title}>charges and slippage: UNAVAILABLE (not in the chain payload) · {age}</span>
      </div>
    </div>
  );
}

// ── Q4 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function Q4View({ ctx }) {
  const { entry, data } = ctx;
  const d = data.decision?.data || {};
  const rows = [...(entry?.strikes_matrix || [])].sort((a, b) => a.strike - b.strike);
  const weights = d.factor_notes?.weights_pct || {};
  const cut = entry?.cutoffs || {}, dcut = d.cutoffs || {};
  return (
    <>
      <Answer id="q4" ctx={ctx} lead={answerQ4(entry, d)} />
      <Card title="Rule readings · ATM ±2" from={OLD_TAB['atm-signals']}>
        <div className={`${s.tblWrap} ${s.ruleTable}`}>
          <table className={s.tbl}>
            <thead><tr><th>Strike</th><th>Reading</th><th className={s.n}>Score ({UNCALIBRATED})</th><th>Band</th><th>Why</th></tr></thead>
            <tbody>
              {rows.length ? rows.map(r => (
                <tr key={r.strike}>
                  <td>{fmtStrike(r.strike)}{r.step_tag ? ` · ${r.step_tag}` : ''}</td>
                  <td>{r.signal?.action && r.signal.action !== 'NEUTRAL' ? `${RULE_MATCH}: ${patternText(r.signal, fmtStrike(r.strike))}` : 'No rule met'}</td>
                  <td className={s.n}>{isNum(r.signal?.tqs_score) ? `${r.signal.tqs_score} /100` : DASH}</td>
                  <td>{r.signal?.score_band ? `${r.signal.score_band}${r.signal.score_band === 'NEUTRAL' ? '' : ` · ${UNCALIBRATED}`}` : DASH}</td><td className={s.wrap}>{r.signal?.reason || DASH}</td>
                </tr>
              )) : <tr><td colSpan={5} className={s.mu}>No rule readings yet.</td></tr>}
            </tbody>
          </table>
        </div>
        <p className={s.caveat} data-testid="mi-rule-cutoffs">Cut-offs {UNCALIBRATED}: rule score ≥ {cut.rule_score_min ?? 65} (≤ {100 - (cut.rule_score_min ?? 65)}), or ≥ {cut.short_buildup_score_min ?? 55} for a short build-up pattern; band HIGH ≥ {cut.band_high_at_least ?? 85}, MEDIUM ≥ {cut.band_medium_at_least ?? 70}; direction ≥ {dcut.direction_bullish_at_least ?? 60} / ≤ {dcut.direction_bearish_at_most ?? 40}; PCR votes ≥ {fixed(dcut.pcr_bullish_above ?? PCR_BAND.bullishAbove, 2)} / ≤ {fixed(dcut.pcr_bearish_below ?? PCR_BAND.bearishBelow, 2)}. No primary source; nothing fitted to outcomes.</p>
        <p className={s.caveat}>{SCORE_NOTE} No rule here has a measured edge. {entry?.top_recommendation?.label ? `Top rule match: ${entry.top_recommendation.strike || ''} (${entry.top_recommendation.label}).` : ''}</p>
      </Card>
      <Card title="Confluence and radar · uncalibrated" from={OLD_TAB.signals}>
        <StateLine st={cardState(data.decision, ctx)} />
        <Kv rows={[
          ['Rule agreement index', isNum(d.agreement_index) ? `${Math.round(d.agreement_index)} / 100 · not a probability` : DASH],
          ['Corridor confluence (uncalibrated)', isNum(d.confluence_score) ? `${d.confluence_score} / 100` : DASH],
          ['Radar weights (uncalibrated)', Object.keys(weights).length ? Object.entries(weights).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ') : DASH],
          ['Factor scores', d.factors ? Object.entries(d.factors).map(([k, v]) => `${k.replace(/_score$/, '').replace(/_/g, ' ')} ${isNum(v) ? v : 'not scored'}`).join(' · ') : DASH],
          ['Direction · state', `${d.direction || DASH} (${UNCALIBRATED} ≥ ${dcut.direction_bullish_at_least ?? 60} / ≤ ${dcut.direction_bearish_at_most ?? 40}) · ${d.operational_state || DASH}`],
          ['Regime', d.regime_title || DASH],
        ]} />
        <p className={s.caveat}>{d.agreement_note || AGREEMENT_NOTE} The rule agreement index is a different number from the flow agreement index in the band.</p>
      </Card>
      <Launchers ctx={ctx} ids={['matrix', 'confluence']} />
    </>
  );
}

// ── Q5 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function Q5View({ ctx }) {
  const { data, walls, frozen, symbol } = ctx;
  const idx = data.indices?.data || {};
  const row = (idx.indices || []).find(r => r?.symbol === symbol) || null;
  const b = idx.breadth;
  return (
    <>
      <Answer id="q5" ctx={ctx} lead={answerQ5(symbol, row, walls, idx.vix, frozen.frozen)} />
      <Card title={`${symbol} · numbers first`} from={`${OLD_TAB['index-chart']}, header and ticker`}>
        <Kv rows={[
          ['Last · vs previous close', row ? (frozen.frozen ? `FROZEN ${price(row.last)} (since ${frozen.since || '15:15'})` : `${price(row.last)} · ${signed(row.change)} (${signed(row.percent_change, 2, '%')})`) : DASH, frozen.frozen ? 'act' : isNum(row?.change) ? (row.change >= 0 ? 'up' : 'down') : undefined],
          ['Open / high / low', row ? `${price(row.open)} / ${price(row.high)} / ${price(row.low)}` : DASH],
          ['Previous session H / L / C', row ? `UNAVAILABLE / UNAVAILABLE / ${price(row.previous_close)} (the index feed carries the close only)` : DASH],
          ['Between the largest OI strikes', walls?.put && walls?.call ? `${fmtStrike(walls.put.strike)} (${walls.put.distance === null ? 'n/a' : signed(walls.put.distance, 1)}) and ${fmtStrike(walls.call.strike)} (${walls.call.distance === null ? 'n/a' : signed(walls.call.distance, 1)})` : DASH],
          ['India VIX', idx.vix ? `${fixed(idx.vix.current, 2)} · ${signed(idx.vix.percent_change, 2, '%')} · context only (D-005)` : DASH],
          ['Breadth (NIFTY 50)', b ? `${b.advances ?? DASH} up / ${b.declines ?? DASH} down${isNum(b.constituents_quoted) ? ` · ${b.constituents_quoted} quoted` : ''}` : DASH],
          [`${symbol} FUT and basis`, 'UNAVAILABLE (not in the Insight feed)'],
          ['Index VWAP', 'UNAVAILABLE (an index has no volume, D-002) · futures VWAP later'],
          ['Event today', 'not on this page (event_calendar.yaml is read by the desk)'],
        ]} />
      </Card>
      <Card title="All indices" from="header and ticker">
        <TickerBar indices={idx.indices} vix={idx.vix} breadth={idx.breadth} error={data.indices?.error} activeSymbols={[symbol]} onSelect={ctx.actions.setSymbol} />
      </Card>
      <Launchers ctx={ctx} ids={['indexChart']} extra={<div><Link className={s.btn} href="/chart">Open in Live chart</Link></div>} />
    </>
  );
}

// ── Reference ───────────────────────────────────────────────────────────────────────────────────────────────────────
export function RefView({ ctx }) {
  const { data } = ctx;
  return (
    <>
      <Answer id="ref" ctx={ctx} lead="Material kept for comparison, not used in session: the original radar's score breakdown and paper bot." />
      <details className={s.details}>
        <summary>Radar score breakdown (reference, {UNCALIBRATED}) <span className={s.from}>from {OLD_TAB.signals}</span></summary>
        <p className={s.caveat}>The original radar&apos;s confluence score and factors, as the service computes them. Its strategy cards are removed (T-898): no strategy suggestion on this page. MarketMind&apos;s ideas are long options only. Decision support only.</p>
        <SignalBlock symbol={ctx.symbol} sig={data.decision?.data} error={data.decision?.error} loading={data.decision?.loading}
          spot={data.oi?.data?.spot_price ?? data.decision?.data?.spot_price} session={ctx.session} now={ctx.now} />
      </details>
      <details className={s.details}>
        <summary>Smart trade bot (paper trading) · not applicable <span className={s.from}>from {OLD_TAB['trade-tracker']}</span></summary>
        <p className={s.caveat}>The original Insight paper bot&apos;s statistics and journal (with MAE and MFE), read-only. MarketMind never trades.</p>
        {ctx.renderers.tracker({ atm: data.atm, session: ctx.session, now: ctx.now, onOpenChart: ctx.actions.openChart, compact: true })}
      </details>
    </>
  );
}

export const QUESTION_VIEWS = { q1: Q1View, q2: Q2View, q3: Q3View, q4: Q4View, q5: Q5View, ref: RefView };
