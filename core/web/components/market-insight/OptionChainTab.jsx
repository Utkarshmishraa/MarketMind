'use client';
import { useState } from 'react';
import s from './MarketInsight.module.css';
import { actionLabel } from './AtmSignalsTable';
import { BtnGroup, BuildupPill, DataStateBar, OiChangeState, Panel } from './ui';
import EmptyState from '@/components/ui/EmptyState';
import { DASH, isNum, lakhs, oiChangePct, price, strike as fmtStrike } from './lib/format';
import { fixed, signedNumber } from '@/lib/ui-core/money.js';
import { chipTone, MODEL_IV_LABEL, modelIvNote, OI_ANALYTICS_PCR5_WINDOW, OI_ANALYTICS_PCR_WINDOW } from './lib/labels';
import { ContractLink } from '@/components/chart/quick-view-context';
import { COLUMN_GROUPS, DEFAULT_STRIKE_WINDOW, STRIKE_WINDOWS, columnGroup, expiryDay } from './model';
import Icon from '@/components/ui/Icon';

/** T-1475: one chain leg as the Contract quick view's contract (the chain's own snapshot facts: price, OI, IV, bid / ask).
 *  The price's time is the leg's own quote time (options.py: timestamp, else lastTradeTime), never the chain's snapshot
 *  time, which stays separate as snapshotAt; a leg with neither has no time (the quick view says "Time unknown"). */
export function chainLegContract(c, k, leg, side) {
  return { symbol: leg?.tradingsymbol, exchange: 'NFO', kind: 'OPTION', underlying: c?.symbol, strike: k, optionType: side, expiry: c?.expiry,
    label: `${c?.symbol || ''} ${fmtStrike(k)} ${side}${c?.expiry ? ` · exp ${c.expiry}` : ''}`.trim(),
    facts: { ltp: leg?.lastPrice, ltpAt: leg?.timestamp || leg?.lastTradeTime || null, snapshotAt: c?.timestamp || null, ltpSource: 'option chain snapshot', oi: leg?.openInterest, iv: leg?.impliedVolatility,
      bid: leg?.bidprice, ask: leg?.askPrice, volume: leg?.totalTradedVolume } };
}

/** A chain cell that opens its leg's quick view (plain text when the chain has no Kite symbol for the leg). */
function LegLink({ c, k, leg, side, children }) {
  return <ContractLink contract={chainLegContract(c, k, leg, side)} data-leg={`${k}${side}`} title={`${fmtStrike(k)} ${side}: contract quick view (Esc closes)`}>{children}</ContractLink>;
}

// Original chain_table.js (OPTION CHAIN MATRIX): pair symbol switch, range (ATM ± 2 / ±10 / ±15 / ALL), spot, ATM, PCR,
// max pain, ATM ± 2 buying / selling counts, source badge; the 13-column table (CE buildup, volume, OI chg %, OI with
// bar, LTP with % and deep-ITM warning | strike with max-pain tag, signal (ATM ± 2), IV | PE side mirrored) and the
// mobile centred view (side focus BOTH / PUTS / CALLS, metric pills SIGNALS / OI / PRICE / OI CHG / VOLUME / DUAL).
// Honesty changes (T-372): build-up is the service's class (the original re-derived it from signs on the client), and
// the ATM ± 2 signal comes from the service's ATM signals (the original invented an "above OTT" test from the price
// change when no OTT value existed). Strike step comes from the chain, not a hard-coded table.

export const METRICS = [['SIGNALS', 'Signals'], ['OI', 'OI'], ['PRICE', 'Price'], ['OICHG', 'OI chg'], ['VOL', 'Volume'], ['DUAL', 'Dual']];

export function chainWindow(rows, atm, range) {
  const list = Array.isArray(rows) ? rows : [];
  if (range === 'ALL') return list;
  const i = list.findIndex(r => r.strikePrice === atm);
  if (i === -1) return list;
  return list.slice(Math.max(0, i - range), Math.min(list.length, i + range + 1));
}

/** Signals of the service's ATM ± 2 matrix for one symbol, by strike, and the buy / sell counts. */
export function atmSignalIndex(atmData, symbol) {
  const entry = (atmData?.data || []).find(e => e.symbol === symbol);
  const byStrike = new Map((entry?.strikes_matrix || []).map(r => [r.strike, r.signal || {}]));
  let buying = 0, selling = 0;
  byStrike.forEach(sg => { if (sg.role === 'BUYER') buying += 1; if (sg.role === 'SELLER') selling += 1; });
  return { byStrike, buying, selling, available: Boolean(entry) };
}

function Ltp({ leg, deep }) {
  return <>{deep ? <span title="Deep in-the-money: lower liquidity, wide spread, exercise risk"><Icon name="warn" size={12} /> </span> : null}
    <span>{fixed(leg?.lastPrice, 2)}</span> <span className={isNum(leg?.pChange) && leg.pChange < 0 ? s.bear : s.bull}>{isNum(leg?.pChange) ? `${leg.pChange >= 0 ? '+' : ''}${leg.pChange.toFixed(0)}%` : DASH}</span></>;
}

function OiCell({ leg, max, side }) {
  const w = isNum(leg?.openInterest) && max ? Math.max(2, Math.min(100, (leg.openInterest / max) * 100)) : 0;
  return <td className={s.oiCell}><span className={`${s.oiBar} ${side === 'CE' ? s.oiBarCe : s.oiBarPe}`} style={{ width: `${w}%` }} />{lakhs(leg?.openInterest)}</td>;
}

function SignalTag({ sig, inCorridor }) {
  if (!inCorridor) return <span className={s.muted} title="Beyond ATM ± 2 strikes">-</span>;
  if (!sig) return <span className={s.muted} title="No signal from the service for this strike">n/a</span>;
  const a = actionLabel(sig.action);
  return <span className="ui-chip" data-tone={chipTone(a.tone)} title={[sig.pattern_label, sig.reason].filter(Boolean).join(' · ')}>{a.text}</span>;   // T-898: a pattern, never BUY / SELL
}

function metricCell(metric, leg, sig, inCorridor, deep, side) {
  const chg = oiChangePct(leg?.openInterest, leg?.changeinOpenInterest);
  if (metric === 'OI') return lakhs(leg?.openInterest);
  if (metric === 'PRICE') return <Ltp leg={leg} deep={deep} />;
  if (metric === 'OICHG') return `${isNum(chg) ? `${chg >= 0 ? '+' : ''}${chg}%` : DASH} (${lakhs(leg?.changeinOpenInterest, { sign: true })})`;
  if (metric === 'VOL') return lakhs(leg?.totalTradedVolume);
  if (metric === 'DUAL') return `${fixed(leg?.lastPrice, 1)} · ${lakhs(leg?.openInterest)}`;
  return <><SignalTag sig={sig} inCorridor={inCorridor} /> <BuildupPill value={leg?.buildup} side={side} full={false} /></>;
}


/** T-3681: one leg's cell of a column group (numbers right-aligned and tabular; build-up a short chip). */
function groupCell(key, leg, ctx) {
  const { c, k, side, deep } = ctx;
  if (key === 'ltp') return <LegLink c={c} k={k} leg={leg} side={side}>{deep ? <span title="Deep in-the-money: lower liquidity, wide spread, exercise risk"><Icon name="warn" size={12} /> </span> : null}{fixed(leg.lastPrice, 2)}</LegLink>;
  if (key === 'chg') return <span className={isNum(leg.pChange) && leg.pChange < 0 ? s.bear : s.bull}>{signedNumber(leg.pChange, 1, '%')}</span>;
  if (key === 'iv') return fixed(leg.impliedVolatility, 1);
  if (key === 'oi') return lakhs(leg.openInterest);
  if (key === 'oiChg') return lakhs(leg.changeinOpenInterest, { sign: true });
  if (key === 'oiChgPct') return signedNumber(oiChangePct(leg.openInterest, leg.changeinOpenInterest), 0, '%');
  if (key === 'vol') return lakhs(leg.totalTradedVolume);
  if (key === 'buildup') return <BuildupPill value={leg.buildup} side={side} full={false} />;
  return DASH;
}

/**
 * T-3681 (owner 16 Nov 2026: "impossible to read at once"): the chain as calls | strike | puts with ONE column group at a
 * time (Prices, Positions (OI) or Flow). The calls' columns mirror the puts' so each side reads outwards from the strike;
 * the two header rows stay in view while the rows scroll (the sticky thead).
 */
export function GroupedChainTable({ c, rows, group, sigs, inCorr }) {
  const g = columnGroup(group);
  const callCols = [...g.cols].reverse();
  const spot = c.spot_price, step = c.strike_step, atmStrike = c.atm_strike, mp = c.max_pain;
  const cellClass = key => (key === 'buildup' ? 'center' : undefined);
  // UI WP-2 (spec OC11): each column's place in its group (0 = the group's main figure); on a phone only rank 0 shows
  // a side (MarketInsight.module.css), so the chain fits the screen. The chain is the Option chain's own full-width strike
  // table (one-design.json allow), so it keeps its mirrored layout instead of the DataTable phone rows
  const rank = key => g.cols.findIndex(([k]) => k === key);
  return (
    <div className={s.tableWrap} data-chain-scroll="" data-column-group={g.id}>
      <table className={`${s.table} ${s.groupedTable}`}>
        <thead>
          <tr><th colSpan={g.cols.length} className="center">Calls (CE)</th><th className="center">Strike</th><th colSpan={g.cols.length} className="center">Puts (PE)</th></tr>
          <tr>{callCols.map(([key, label]) => <th key={`ce-${key}`} className={cellClass(key)} data-col={`ce-${key}`} data-col-rank={rank(key)}>{label}</th>)}
            <th className="center">{g.id === 'flow' ? 'Strike · pattern' : 'Strike'}</th>
            {g.cols.map(([key, label]) => <th key={`pe-${key}`} className={cellClass(key)} data-col={`pe-${key}`} data-col-rank={rank(key)}>{label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map(r => {
            const k = r.strikePrice, ce = r.CE || {}, pe = r.PE || {};
            const callItm = isNum(spot) && k < spot, putItm = isNum(spot) && k > spot;
            const ceCtx = { c, k, side: 'CE', deep: callItm && isNum(step) && spot - k >= 3 * step };
            const peCtx = { c, k, side: 'PE', deep: putItm && isNum(step) && k - spot >= 3 * step };
            return (
              <tr key={k} className={k === atmStrike ? s.atmRow : undefined} data-strike={k}>
                {callCols.map(([key]) => <td key={`ce-${key}`} data-col-rank={rank(key)} className={[callItm ? s.itmCall : '', cellClass(key) || ''].join(' ').trim() || undefined}>{groupCell(key, ce, ceCtx)}</td>)}
                <td className="center"><strong>{fmtStrike(k)}</strong>{k === atmStrike ? <> <span className="ui-chip" data-tone="act">ATM</span></> : null}{k === mp ? <> <span className="ui-chip" data-tone="dec">Max pain</span></> : null}
                  {g.id === 'flow' ? <div><SignalTag sig={sigs.byStrike.get(k)} inCorridor={inCorr(k)} /></div> : null}</td>
                {g.cols.map(([key]) => <td key={`pe-${key}`} data-col-rank={rank(key)} className={[putItm ? s.itmPut : '', cellClass(key) || ''].join(' ').trim() || undefined}>{groupCell(key, pe, peCtx)}</td>)}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function ChainView({ symbols, active, setActive, chain, atm, session, now, compact = false }) {
  // T-3681: in the Option tables section (compact) the chain opens on ATM ± 2 strikes and one column group
  const [range, setRange] = useState(compact ? DEFAULT_STRIKE_WINDOW : 10);
  const [group, setGroup] = useState(COLUMN_GROUPS[0].id);
  const [view, setView] = useState(compact ? 'COMPACT' : 'TABLE');
  const [side, setSide] = useState('BOTH');
  const [metric, setMetric] = useState('SIGNALS');
  const c = chain.data || {};
  const step = c.strike_step;
  const atmStrike = c.atm_strike, spot = c.spot_price, mp = c.max_pain;
  const rows = chainWindow(c.strikes, atmStrike, range);
  const sigs = atmSignalIndex(atm?.data, active);
  const maxCe = Math.max(0, ...rows.map(r => r.CE?.openInterest || 0));
  const maxPe = Math.max(0, ...rows.map(r => r.PE?.openInterest || 0));
  const maxCeV = Math.max(0, ...rows.map(r => r.CE?.totalTradedVolume || 0));
  const maxPeV = Math.max(0, ...rows.map(r => r.PE?.totalTradedVolume || 0));
  const heat = (v, max) => (!max || !isNum(v) ? undefined : v >= max * 0.75 ? 0.22 : v >= max * 0.45 ? 0.14 : v >= max * 0.25 ? 0.07 : undefined);
  const inCorr = k => isNum(step) && isNum(atmStrike) && Math.abs(k - atmStrike) <= 2 * step + 0.1;
  return (
    <Panel title={compact ? null : 'Option chain matrix'} actions={compact ? <span className={s.headerGroup}>
      <BtnGroup label="Strikes" value={range} onChange={setRange} options={STRIKE_WINDOWS.map(([v, t]) => [v, t])} />
      <BtnGroup label="Columns" value={group} onChange={setGroup} options={COLUMN_GROUPS.map(x => [x.id, x.label])} />
    </span> : <span className={s.headerGroup}>
      <BtnGroup label="Chain symbol" value={active} onChange={setActive} options={symbols.map(x => [x, x])} />
      <BtnGroup label="Chain range" value={range} onChange={setRange} options={[[2, 'ATM ± 2', 'Focus on the ATM ± 2 signals'], [10, '±10'], [15, '±15'], ['ALL', 'All']]} />
      <BtnGroup label="Chain view" value={view} onChange={setView} options={[['TABLE', 'Table'], ['COMPACT', 'Centred (compact)']]} />
    </span>}>
      <div className={s.headerGroup}>
        <span>SPOT: <strong>{price(spot, 1)}</strong></span>
        <span>ATM: <strong>{fmtStrike(atmStrike)}</strong></span>
        <span title={OI_ANALYTICS_PCR_WINDOW}>PCR ({OI_ANALYTICS_PCR_WINDOW}): <strong>{fixed(c.pcr, 2)}</strong></span>
        <span title={OI_ANALYTICS_PCR5_WINDOW}>PCR ({OI_ANALYTICS_PCR5_WINDOW}): <strong>{fixed(c.pcr_atm_5, 2)}</strong></span>
        <span>MAX PAIN: <strong>{fmtStrike(mp)}</strong></span>
        <span>ATM ± 2: <strong>{sigs.available ? `${sigs.buying} long build-up` : DASH}</strong> | <strong>{sigs.available ? `${sigs.selling} short build-up` : DASH}</strong> patterns (not yet tested on past data)</span>
        <span className={s.tiny}>Expiry {expiryDay(c.expiry)} · lot {c.lot_size ?? DASH} · step {step ?? DASH}</span>
      </div>
      <DataStateBar data={chain.data} error={chain.error} loading={chain.loading} session={session} now={now}
        extra={<OiChangeState status={c.oi_change_status} session={session} />} />
      {!rows.length ? <EmptyState state="waiting" what={`the option chain for ${active}`} />
        : compact ? <GroupedChainTable c={c} rows={rows} group={group} sigs={sigs} inCorr={inCorr} /> : view === 'TABLE' ? (
        <div className={s.tableWrap} data-chain-scroll="">
          <table className={s.table}>
            <thead>
              <tr><th colSpan={5} className="center">Call</th><th className="center">Strike</th><th className="center" title="Service ATM ± 2 rule matches">Signal (ATM±2)</th><th className="center" title={modelIvNote(c.iv_basis)}>Model IV</th><th colSpan={5} className="center">Put</th></tr>
              <tr><th className="left">Buildup</th><th>Volume</th><th>OI chg%</th><th>OI</th><th>LTP</th><th className="center">Strike</th><th className="center">Signal (ATM±2)</th><th className="center" title={modelIvNote(c.iv_basis)}>{MODEL_IV_LABEL} (CE / PE)</th>
                <th>LTP</th><th>OI</th><th>OI chg%</th><th>Volume</th><th className="left">Buildup</th></tr>
            </thead>
            <tbody>
              {rows.map(r => {
                const k = r.strikePrice, ce = r.CE || {}, pe = r.PE || {};
                const callItm = isNum(spot) && k < spot, putItm = isNum(spot) && k > spot;
                const deepC = callItm && isNum(step) && spot - k >= 3 * step, deepP = putItm && isNum(step) && k - spot >= 3 * step;
                const cc = oiChangePct(ce.openInterest, ce.changeinOpenInterest), pc = oiChangePct(pe.openInterest, pe.changeinOpenInterest);
                const ci = callItm ? s.itmCall : undefined, pi = putItm ? s.itmPut : undefined;
                return (
                  <tr key={k} className={k === atmStrike ? s.atmRow : undefined}>
                    <td className={`left ${ci || ''}`}><BuildupPill value={ce.buildup} side="CE" full={false} /></td>
                    <td className={ci} style={{ background: heat(ce.totalTradedVolume, maxCeV) ? `color-mix(in srgb, var(--ce, var(--act)) ${Math.round(heat(ce.totalTradedVolume, maxCeV) * 100)}%, transparent)` : undefined }}>{lakhs(ce.totalTradedVolume)}</td>
                    <td className={ci}>{isNum(cc) ? `${cc >= 0 ? '+' : ''}${cc}%` : DASH}</td>
                    <OiCell leg={ce} max={maxCe} side="CE" />
                    <td className={ci}><LegLink c={c} k={k} leg={ce} side="CE"><Ltp leg={ce} deep={deepC} /></LegLink></td>
                    <td className="center"><strong>{fmtStrike(k)}</strong>{k === mp ? <div><span className="ui-chip" data-tone="dec">Max Pain</span></div> : null}</td>
                    <td className="center"><SignalTag sig={sigs.byStrike.get(k)} inCorridor={inCorr(k)} /></td>
                    <td className="center">{fixed(ce.impliedVolatility, 1)} / {fixed(pe.impliedVolatility, 1)}</td>
                    <td className={pi}><LegLink c={c} k={k} leg={pe} side="PE"><Ltp leg={pe} deep={deepP} /></LegLink></td>
                    <OiCell leg={pe} max={maxPe} side="PE" />
                    <td className={pi}>{isNum(pc) ? `${pc >= 0 ? '+' : ''}${pc}%` : DASH}</td>
                    <td className={pi} style={{ background: heat(pe.totalTradedVolume, maxPeV) ? `color-mix(in srgb, var(--pe, var(--dec)) ${Math.round(heat(pe.totalTradedVolume, maxPeV) * 100)}%, transparent)` : undefined }}>{lakhs(pe.totalTradedVolume)}</td>
                    <td className={`left ${pi || ''}`}><BuildupPill value={pe.buildup} side="PE" full={false} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className={s.column}>
          <div className={s.headerGroup}>
            <BtnGroup label="Side focus" value={side} onChange={setSide} options={[['BOTH', 'Both (dual)'], ['PUTS', 'Puts focus'], ['CALLS', 'Calls focus']]} />
            {side === 'BOTH' && <BtnGroup label="Metric" value={metric} onChange={setMetric} options={METRICS} />}
          </div>
          <div className={s.tableWrap} data-chain-scroll="">
            <table className={s.table}>
              <thead><tr>
                {side === 'PUTS' ? <><th className="center">Strike</th><th className="left">Put signals</th><th>Put OI (chg%)</th><th>LTP / chg%</th></>
                  : side === 'CALLS' ? <><th>LTP / chg%</th><th>Call OI (chg%)</th><th className="left">Call signals</th><th className="center">Strike</th></>
                    : <><th>Calls (CE) · {METRICS.find(m => m[0] === metric)[1]}</th><th className="center">Strike</th><th className="left">Puts (PE) · {METRICS.find(m => m[0] === metric)[1]}</th></>}
              </tr></thead>
              <tbody>
                {rows.map(r => {
                  const k = r.strikePrice, ce = r.CE || {}, pe = r.PE || {};
                  const sig = sigs.byStrike.get(k), corr = inCorr(k);
                  const tags = <>{k === atmStrike ? <span className="ui-chip" data-tone="act">ATM</span> : null}{k === mp ? <span className="ui-chip" data-tone="dec">Max Pain</span> : null}</>;
                  const deepC = isNum(spot) && isNum(step) && spot - k >= 3 * step, deepP = isNum(spot) && isNum(step) && k - spot >= 3 * step;
                  const oiTxt = leg => { const p = oiChangePct(leg.openInterest, leg.changeinOpenInterest); return `${lakhs(leg.openInterest)} (${isNum(p) ? `${p >= 0 ? '+' : ''}${p}%` : DASH})`; };
                  if (side === 'PUTS') return <tr key={k} className={k === atmStrike ? s.atmRow : undefined}><td className="center"><strong>{fmtStrike(k)}</strong> {tags}</td>
                    <td className="left"><SignalTag sig={sig} inCorridor={corr} /> <BuildupPill value={pe.buildup} side="PE" /></td><td>{oiTxt(pe)}</td><td><LegLink c={c} k={k} leg={pe} side="PE"><Ltp leg={pe} deep={deepP} /></LegLink></td></tr>;
                  if (side === 'CALLS') return <tr key={k} className={k === atmStrike ? s.atmRow : undefined}><td><LegLink c={c} k={k} leg={ce} side="CE"><Ltp leg={ce} deep={deepC} /></LegLink></td><td>{oiTxt(ce)}</td>
                    <td className="left"><SignalTag sig={sig} inCorridor={corr} /> <BuildupPill value={ce.buildup} side="CE" /></td><td className="center"><strong>{fmtStrike(k)}</strong> {tags}</td></tr>;
                  return <tr key={k} className={k === atmStrike ? s.atmRow : undefined}><td><LegLink c={c} k={k} leg={ce} side="CE">{metricCell(metric, ce, sig, corr, deepC, 'CE')}</LegLink></td>
                    <td className="center"><strong>{fmtStrike(k)}</strong> {tags}{corr && sig ? <div><SignalTag sig={sig} inCorridor /></div> : null}</td>
                    <td className="left"><LegLink c={c} k={k} leg={pe} side="PE">{metricCell(metric, pe, sig, corr, deepP, 'PE')}</LegLink></td></tr>;
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <p className={s.caveat}>OI in units (contracts × lot size) · change vs the previous close.</p><p className={s.caveat}>Build-up = price vs OI quadrant: a label, not an observed trade.</p>
    </Panel>
  );
}

export default function OptionChainTab({ symbols, chains, atm, session, now }) {
  const [active, setActive] = useState(symbols[0]);
  const i = Math.max(0, symbols.indexOf(active));
  const sym = symbols.includes(active) ? active : symbols[0];
  return <ChainView symbols={symbols} active={sym} setActive={setActive} chain={chains[i] || {}} atm={atm} session={session} now={now} />;
}
