'use client';
import { useState } from 'react';
import Link from 'next/link';
import s from './MarketInsightV2.module.css';
import { AnswerCard, Card, DrawerLauncher, Kv, Pill, Seg, StateLine, Term } from './parts';
import { TEACH } from './teach';
import {
  QUESTIONS, answerQ1, answerQ2, answerQ3, answerQ4, answerQ5, buildupCounts, cardState, chainLeg, countsWords,
  liquidity, lotsText, pickerContracts, toLots, wallInTheWay,
} from './model';
import { TABS } from '../MarketInsight';
import TickerBar from '../TickerBar';
import { ChainView } from '../OptionChainTab';
import { SmartMoneyBlock } from '../SmartMoneyTab';
import { SignalBlock } from '../SignalRadarTab';
import { visibleStrikes } from '../OiAnalyticsTab';
import { BuildupPill } from '../ui';
import { DASH, enumLabel, fixed, isNum, lakhs, price, rupees, signed, strike as fmtStrike } from '../lib/format';
import { formatOiLakh } from './oi-format';
import { AGREEMENT_NOTE, RULE_MATCH, SCORE_NOTE } from '../lib/labels';

// T-392.3 / T-392.4: five questions plus Reference. Each opens with a factual answer card, then the detail panels taken
// from the old tabs (labelled "from <old tab>"), then on-demand chart drawers. Every field of the T-387 checklist sits
// in one of these places (tests/market-insight-fields.test.jsx, LOCATIONS).

export const OLD_TAB = Object.fromEntries(TABS);   // id -> the original tab label (the "from" provenance)
const qTitle = id => QUESTIONS.find(q => q.id === id)?.title;

function Answer({ id, ctx, lead }) {
  const st = cardState(ctx.mainQuery?.(id), ctx);
  return (
    <AnswerCard title={qTitle(id)} lead={lead} teach={TEACH[id]} learn={ctx.learn} whyOpen={ctx.aWhy} onWhy={ctx.actions.toggleAWhy}
      onTerm={ctx.actions.openTerm} tour={ctx.tourTarget === 'answer'}
      meta={<>{ctx.symbol} · <StateLine st={st} /> · Δ {ctx.baselineText} · <Term id="kite" onOpen={ctx.actions.openTerm}>Kite-derived</Term></>} />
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
  return (
    <div className={s.butterfly} role="img" aria-label="Open interest butterfly chart: calls left, puts right, strike in the middle">
      <div className={s.butterflyHead}><span>CALL OI</span><span>STRIKE</span><span>PUT OI</span></div>
      {rows.map(row => <div className={s.butterflyRow} key={row.strike} data-atm={row.is_atm || undefined}>
        <span className={s.butterflyCe}><i style={{width: width(row.ce_oi)}} /></span>
        <b>{fmtStrike(row.strike)}{row.is_atm ? ' · ATM' : ''}</b>
        <span className={s.butterflyPe}><i style={{width: width(row.pe_oi)}} /></span>
      </div>)}
      {!rows.length && <p className={s.caveat}>Open interest by strike is UNAVAILABLE in the current payload.</p>}
      <small className={s.butterflyLegend}>CE ← OI units → PE · recorded ATM ±4 · {oi.change_basis || ctx.baselineText}</small>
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
      <details className={s.tableFold}>
        <summary>Table · open interest by strike (ATM ±{range})</summary>
        <Card title="Open interest by strike · recorded ATM ±20 window · L units and lots" from={`${OLD_TAB['oi-analytics']}, ${OLD_TAB.chain}`}
        actions={<Seg label="Strike window" value={range} onChange={setRange} options={[[4, 'ATM ±4'], [10, '±10'], [20, '±20']]} />}>
        {oi.oi_change_status && oi.oi_change_status !== 'READY' ? <Pill tone="act">OI change: {oi.oi_change_status}</Pill> : null}
        <div className={s.tblWrap}>
          <table className={s.tbl}>
            <thead><tr><th className={s.n}>CE ΔOI (L)</th><th className={s.n}>CE OI (lots)</th><th className={s.n}>CE OI (L)</th><th className={s.k}>Strike</th>
              <th className={s.n}>PE OI (L)</th><th className={s.n}>PE OI (lots)</th><th className={s.n}>PE ΔOI (L)</th></tr></thead>
            <tbody>
              {rows.length ? rows.map(r => (
                <tr key={r.strike} data-atm={r.is_atm ? 'true' : 'false'}>
                  <td className={s.n}>{formatOiLakh(r.ce_oi_chg, { sign: true })}</td><td className={s.n}>{toLots(r.ce_oi, lotSize)?.toLocaleString('en-IN') ?? 'n/a'}</td>
                  <td className={`${s.n} ${s.shadeCe}`} style={w(r.ce_oi)}>{formatOiLakh(r.ce_oi)}</td>
                  <td className={s.k}>{fmtStrike(r.strike)}{r.is_atm ? ' ATM' : ''}{r.is_max_pain ? ' · max pain' : ''}</td>
                  <td className={`${s.n} ${s.shadePe}`} style={w(r.pe_oi)}>{formatOiLakh(r.pe_oi)}</td><td className={s.n}>{toLots(r.pe_oi, lotSize)?.toLocaleString('en-IN') ?? 'n/a'}</td>
                  <td className={s.n}>{formatOiLakh(r.pe_oi_chg, { sign: true })}</td>
                </tr>
              )) : <tr><td colSpan={7} className={s.mu}>No strike OI in the OI payload yet.</td></tr>}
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
      <Answer id="q2" ctx={ctx} lead={answerQ2(counts, ctx.baselineText)} />
      <Card title={`Build-up near the money · ATM ±2 · ${ctx.baselineText}`} from={`${OLD_TAB['atm-signals']}, ${OLD_TAB.chain}`}>
        <div className={s.tblWrap}>
          <table className={s.tbl}>
            <thead><tr><th className={s.n}>CE OI</th><th className={s.n}>CE ΔOI</th><th className={s.n}>CE LTP</th><th>CE class</th><th className={s.k}>Strike</th>
              <th>PE class</th><th className={s.n}>PE LTP</th><th className={s.n}>PE ΔOI</th><th className={s.n}>PE OI</th><th className={s.n}>Strike PCR</th><th>Dominant writer</th></tr></thead>
            <tbody>
              {rows.length ? rows.map(r => (
                <tr key={r.strike} data-atm={r.strike === entry?.atm_strike ? 'true' : 'false'}>
                  <td className={s.n}>{r.call?.oi_formatted || lakhs(r.call?.oi)}<br /><span className={s.dim}>{lotsText(r.call?.oi, lotSize)}</span></td>
                  <td className={s.n}>{r.call?.oi_chg_formatted || DASH}</td><td className={s.n}>{rupees(r.call?.ltp, 1)}</td><td><BuildupPill value={r.call?.buildup} /></td>
                  <td className={s.k}>{fmtStrike(r.strike)}{r.step_tag ? <><br /><span className={s.dim}>{r.step_tag}</span></> : null}</td>
                  <td><BuildupPill value={r.put?.buildup} /></td><td className={s.n}>{rupees(r.put?.ltp, 1)}</td><td className={s.n}>{r.put?.oi_chg_formatted || DASH}</td>
                  <td className={s.n}>{r.put?.oi_formatted || lakhs(r.put?.oi)}<br /><span className={s.dim}>{lotsText(r.put?.oi, lotSize)}</span></td>
                  <td className={s.n}>{fixed(r.strike_pcr, 2)}</td><td>{r.dominant_writer || DASH}</td>
                </tr>
              )) : <tr><td colSpan={11} className={s.mu}>No ATM ±2 rows for {ctx.symbol} yet{entry?.reason ? `: ${entry.reason}` : ''}.</td></tr>}
            </tbody>
          </table>
        </div>
        <p className={s.caveat}>Counts: calls {countsWords(counts.ce)}; puts {countsWords(counts.pe)}. Strike PCR = put OI ÷ call OI at that one strike. Build-up = the service&apos;s price-vs-OI quadrant: consistent with, not proof of, who traded.</p>
      </Card>
      <div className={s.two}>
        <Card title="OI-change premium flow" from={OLD_TAB['smart-money']}>
          <SmartMoneyBlock symbol={ctx.symbol} sm={data.smartMoney?.data} error={data.smartMoney?.error} loading={data.smartMoney?.loading} oiData={oi} session={ctx.session} now={ctx.now} />
        </Card>
        <Card title="Writer pressure and dominant writer" from={`${OLD_TAB['oi-analytics']}, ${OLD_TAB['atm-signals']}`}>
          <Kv rows={[
            ['Writer pressure (OI share)', pressure ? `${pressure.put_writer_pressure_pct}% PE : ${pressure.call_writer_pressure_pct}% CE` : DASH],
            ['Dominant side', pressure ? enumLabel(pressure.dominant_side) : DASH],
            ['Dominant writer at ATM', atmRow?.dominant_writer || DASH],
            ['Flow agreement index', isNum(data.smartMoney?.data?.agreement_index) ? `${Math.round(data.smartMoney.data.agreement_index)} / 100 · not a probability` : DASH],
          ]} />
          <p className={s.caveat}>Share of open OI; who holds or wrote it is not observable. {AGREEMENT_NOTE}</p>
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
  const liq = contract ? liquidity(chainLeg(chain, contract.strike, contract.type), { lotSize, maxSpreadPct: oq.max_bid_ask_spread_percent }) : null;
  const way = wallInTheWay(walls, contract);
  const chainSt = cardState(data.chain, ctx);
  const expiryNote = expiry.known ? `${expiry.label}${expiry.sessionsLeft !== null ? ` · ${expiry.sessionsLeft} trading sessions incl. today` : ''}${expiry.isExpiryDay ? ' · expiry day: IV and theta unstable (under 1 day to the settlement instant)' : ''}` : 'UNAVAILABLE';
  const spreadText = !liq || liq.spread === null ? 'UNAVAILABLE (no bid/ask in this snapshot)'
    : `₹${liq.spread.toFixed(2)} = ${liq.spreadLot === null ? '₹/lot n/a' : `₹${liq.spreadLot.toFixed(2)}/lot`} · ${liq.spreadPct}% of premium (limit ${oq.max_bid_ask_spread_percent ?? 'n/a'}%, UNVALIDATED)`;
  return (
    <>
      <Answer id="q3" ctx={ctx} lead={answerQ3(ctx.symbol, contract, liq)} />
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
        <Kv rows={[
          ['Premium (LTP)', liq ? `${rupees(liq.ltp)} · Kite ${chainSt ? (chainSt.kind === 'LIVE' ? `${chainSt.age ?? DASH} s` : chainSt.label) : DASH}` : DASH],
          ['Bid / ask (Kite depth)', liq && liq.bid !== null && liq.ask !== null ? `${price(liq.bid)} / ${price(liq.ask)}` : 'UNAVAILABLE (no depth in this snapshot)'],
          ['Spread', spreadText, liq?.spreadOk === false ? 'act' : liq?.spreadOk ? 'ok' : undefined],
          ['Volume today', liq ? `${lakhs(liq.volume)} units · ${lotsText(liq.volume, lotSize)}` : DASH],
          ['Open interest', liq ? `${lakhs(liq.oi)} units · ${lotsText(liq.oi, lotSize)} · Δ ${lakhs(liq.oiChange, { sign: true })} ${ctx.baselineText}` : DASH],
          ['IV', frozen.frozen ? 'UNAVAILABLE after the index freeze (spot frozen)' : liq && isNum(liq.iv) ? `${fixed(liq.iv, 1)}% · percentile n/a until 20 sessions (T-320)` : DASH, frozen.frozen ? 'act' : undefined],
          ['Delta / theta per lot (model)', 'UNAVAILABLE: the Insight feed carries no per-strike delta or theta'],
          ['Cost of 1 lot', liq?.costLot !== null && liq ? `₹${price(liq.costLot)} (premium × lot ${lotSize ?? 'n/a'})` : DASH],
          ['Lots that fit your capital cap', 'UNAVAILABLE on this page (sizing lives on the desk, T-400)'],
          ['Largest OI in the way', !way ? DASH : way.ahead
            ? `${way.type === 'CE' ? 'call' : 'put'} ${fmtStrike(way.strike)}${way.weak ? ' (WEAK)' : ''} · ${Math.abs(way.pts)} pts ${way.type === 'CE' ? 'above' : 'below'} the strike`
            : `none ahead: the largest ${way.type === 'CE' ? 'call' : 'put'} OI (${fmtStrike(way.strike)}) is ${Math.abs(way.pts)} pts ${way.type === 'CE' ? 'below' : 'above'} the strike`],
          ['Expiry', expiryNote],
          ['Gate floors (risk.yaml, UNVALIDATED)', `volume ≥ ${oq.min_option_volume ?? 'n/a'} · OI ≥ ${oq.min_option_oi ?? 'n/a'} (unit as the gate reads the live quote; to confirm)`],
        ]} />
        <p className={s.caveat}>Bid and ask come from Kite market depth in the chain snapshot (options.py best bid/ask). The Orchestrator gate re-reads the live quote at approval. Decision support only.</p>
      </Card>
      <Card title="Full chain" from={OLD_TAB.chain}>
        <ChainView symbols={ctx.symbols} active={ctx.symbol} setActive={ctx.actions.setSymbol} chain={data.chain || {}} atm={data.atm} session={ctx.session} now={ctx.now} />
      </Card>
      <Launchers ctx={ctx} ids={['pvo', 'optionChart']} />
    </>
  );
}

// ── Q4 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function Q4View({ ctx }) {
  const { entry, data } = ctx;
  const d = data.decision?.data || {};
  const rows = [...(entry?.strikes_matrix || [])].sort((a, b) => a.strike - b.strike);
  const weights = d.factor_notes?.weights_pct || {};
  return (
    <>
      <Answer id="q4" ctx={ctx} lead={answerQ4(entry, d)} />
      <Card title="Rule readings · ATM ±2" from={OLD_TAB['atm-signals']}>
        <div className={s.tblWrap}>
          <table className={s.tbl}>
            <thead><tr><th>Strike</th><th>Reading</th><th className={s.n}>Score (uncalibrated)</th><th>Band</th><th>Why</th></tr></thead>
            <tbody>
              {rows.length ? rows.map(r => (
                <tr key={r.strike}>
                  <td>{fmtStrike(r.strike)}{r.step_tag ? ` · ${r.step_tag}` : ''}</td>
                  <td>{r.signal?.action && r.signal.action !== 'NEUTRAL' ? `${RULE_MATCH}: ${r.signal.action_label || enumLabel(r.signal.action)}` : 'No rule met'}</td>
                  <td className={s.n}>{isNum(r.signal?.tqs_score) ? `${r.signal.tqs_score} /100` : DASH}</td>
                  <td>{r.signal?.score_band || DASH}</td><td className={s.wrap}>{r.signal?.reason || DASH}</td>
                </tr>
              )) : <tr><td colSpan={5} className={s.mu}>No rule readings yet.</td></tr>}
            </tbody>
          </table>
        </div>
        <p className={s.caveat}>{SCORE_NOTE} No rule here has a measured edge. {entry?.top_recommendation?.label ? `Top rule match: ${entry.top_recommendation.strike || ''} (${entry.top_recommendation.label}).` : ''}</p>
      </Card>
      <Card title="Confluence and radar · uncalibrated" from={OLD_TAB.signals}>
        <StateLine st={cardState(data.decision, ctx)} />
        <Kv rows={[
          ['Rule agreement index', isNum(d.agreement_index) ? `${Math.round(d.agreement_index)} / 100 · not a probability` : DASH],
          ['Corridor confluence (uncalibrated)', isNum(d.confluence_score) ? `${d.confluence_score} / 100` : DASH],
          ['Radar weights (uncalibrated)', Object.keys(weights).length ? Object.entries(weights).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ') : DASH],
          ['Factor scores', d.factors ? Object.entries(d.factors).map(([k, v]) => `${k.replace(/_score$/, '').replace(/_/g, ' ')} ${v}`).join(' · ') : DASH],
          ['Direction · state', `${d.direction || DASH} · ${d.operational_state || DASH}`],
          ['Regime', d.regime_title || DASH],
        ]} />
        <p className={s.caveat}>{d.agreement_note || AGREEMENT_NOTE} The rule agreement index is a different number from the flow agreement index in the band.</p>
      </Card>
      <Card title="Option confluence" from={OLD_TAB['option-confluence']}>
        {ctx.renderers.confluence({ symbol: ctx.symbol, session: ctx.session, now: ctx.now, onOpenChart: ctx.actions.openChart })}
      </Card>
      <Launchers ctx={ctx} ids={['matrix']} />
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
      <Answer id="ref" ctx={ctx} lead="Material kept for comparison, not used in session: the original seller view and paper bot." />
      <details className={s.details}>
        <summary>Seller view (reference, not MarketMind&apos;s ideas) <span className={s.from}>from {OLD_TAB.signals}</span></summary>
        <p className={s.caveat}>The original radar&apos;s option-seller and buyer strategies, as the service builds them. Model POP is a risk-neutral model value, not a measured hit rate. MarketMind&apos;s ideas are long options only. Decision support only.</p>
        <SignalBlock symbol={ctx.symbol} sig={data.decision?.data} error={data.decision?.error} loading={data.decision?.loading}
          spot={data.oi?.data?.spot_price ?? data.decision?.data?.spot_price} session={ctx.session} now={ctx.now} />
      </details>
      <details className={s.details}>
        <summary>Smart trade bot (paper trading) · not applicable <span className={s.from}>from {OLD_TAB['trade-tracker']}</span></summary>
        <p className={s.caveat}>The original Insight paper bot&apos;s statistics and journal (with MAE and MFE), read-only. MarketMind never trades.</p>
        {ctx.renderers.tracker({ atm: data.atm, session: ctx.session, now: ctx.now, onOpenChart: ctx.actions.openChart })}
      </details>
    </>
  );
}

export const QUESTION_VIEWS = { q1: Q1View, q2: Q2View, q3: Q3View, q4: Q4View, q5: Q5View, ref: RefView };
