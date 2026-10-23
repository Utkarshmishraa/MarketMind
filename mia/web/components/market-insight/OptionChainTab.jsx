'use client';
import { useState } from 'react';
import s from './MarketInsight.module.css';
import { actionLabel } from './AtmSignalsTable';
import { BtnGroup, BuildupPill, DataStateBar, Empty, Panel, Pill } from './ui';
import { DASH, fixed, isNum, lakhs, oiChangePct, price, strike as fmtStrike } from './lib/format';
import { MODEL_IV_LABEL, OI_ANALYTICS_PCR5_WINDOW, OI_ANALYTICS_PCR_WINDOW, modelIvNote } from './lib/labels';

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
  return <>{deep ? <span title="Deep in-the-money: lower liquidity, wide spread, exercise risk">⚠️ </span> : null}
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
  return <Pill tone={a.tone} title={[sig.pattern_label, sig.reason].filter(Boolean).join(' · ')}>{a.text}</Pill>;   // T-898: a pattern, never BUY / SELL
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

export function ChainView({ symbols, active, setActive, chain, atm, session, now, compact = false }) {
  const [range, setRange] = useState(10);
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
    <Panel title="Option chain matrix" actions={<span className={s.headerGroup}>
      <BtnGroup label="Chain symbol" value={active} onChange={setActive} options={symbols.map(x => [x, x])} />
      <BtnGroup label="Chain range" value={range} onChange={setRange} options={[[2, 'ATM ± 2', 'Focus on the ATM ± 2 signals'], [10, '±10'], [15, '±15'], ['ALL', 'All']]} />
      {!compact && <BtnGroup label="Chain view" value={view} onChange={setView} options={[['TABLE', 'Table'], ['COMPACT', 'Centred (compact)']]} />}
    </span>}>
      <div className={s.headerGroup}>
        <span>SPOT: <strong>{price(spot, 1)}</strong></span>
        <span>ATM: <strong>{fmtStrike(atmStrike)}</strong></span>
        <span title={OI_ANALYTICS_PCR_WINDOW}>PCR ({OI_ANALYTICS_PCR_WINDOW}): <strong>{fixed(c.pcr, 2)}</strong></span>
        <span title={OI_ANALYTICS_PCR5_WINDOW}>PCR ({OI_ANALYTICS_PCR5_WINDOW}): <strong>{fixed(c.pcr_atm_5, 2)}</strong></span>
        <span>MAX PAIN: <strong>{fmtStrike(mp)}</strong></span>
        <span>ATM ± 2: <strong>{sigs.available ? `${sigs.buying} long build-up` : DASH}</strong> | <strong>{sigs.available ? `${sigs.selling} short build-up` : DASH}</strong> patterns (not yet tested on past data)</span>
        <span className={s.tiny}>Expiry {c.expiry || DASH} · lot {c.lot_size ?? DASH} · step {step ?? DASH}</span>
      </div>
      <DataStateBar data={chain.data} error={chain.error} loading={chain.loading} session={session} now={now}
        extra={c.oi_change_status && c.oi_change_status !== 'READY' ? <span className={s.watch}>OI change: {c.oi_change_status}</span> : null} />
      {!rows.length ? <Empty>Awaiting option chain data for {active}…</Empty> : view === 'TABLE' ? (
        <div className={s.tableWrap}>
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
                    <td className={ci} style={{ background: heat(ce.totalTradedVolume, maxCeV) ? `rgba(241,128,116,${heat(ce.totalTradedVolume, maxCeV)})` : undefined }}>{lakhs(ce.totalTradedVolume)}</td>
                    <td className={ci}>{isNum(cc) ? `${cc >= 0 ? '+' : ''}${cc}%` : DASH}</td>
                    <OiCell leg={ce} max={maxCe} side="CE" />
                    <td className={ci}><Ltp leg={ce} deep={deepC} /></td>
                    <td className="center"><strong>{fmtStrike(k)}</strong>{k === mp ? <div><Pill tone="cover">Max Pain</Pill></div> : null}</td>
                    <td className="center"><SignalTag sig={sigs.byStrike.get(k)} inCorridor={inCorr(k)} /></td>
                    <td className="center">{fixed(ce.impliedVolatility, 1)} / {fixed(pe.impliedVolatility, 1)}</td>
                    <td className={pi}><Ltp leg={pe} deep={deepP} /></td>
                    <OiCell leg={pe} max={maxPe} side="PE" />
                    <td className={pi}>{isNum(pc) ? `${pc >= 0 ? '+' : ''}${pc}%` : DASH}</td>
                    <td className={pi} style={{ background: heat(pe.totalTradedVolume, maxPeV) ? `rgba(198,242,119,${heat(pe.totalTradedVolume, maxPeV)})` : undefined }}>{lakhs(pe.totalTradedVolume)}</td>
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
          <div className={s.tableWrap}>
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
                  const tags = <>{k === atmStrike ? <Pill tone="watch">ATM</Pill> : null}{k === mp ? <Pill tone="cover">Max Pain</Pill> : null}</>;
                  const deepC = isNum(spot) && isNum(step) && spot - k >= 3 * step, deepP = isNum(spot) && isNum(step) && k - spot >= 3 * step;
                  const oiTxt = leg => { const p = oiChangePct(leg.openInterest, leg.changeinOpenInterest); return `${lakhs(leg.openInterest)} (${isNum(p) ? `${p >= 0 ? '+' : ''}${p}%` : DASH})`; };
                  if (side === 'PUTS') return <tr key={k} className={k === atmStrike ? s.atmRow : undefined}><td className="center"><strong>{fmtStrike(k)}</strong> {tags}</td>
                    <td className="left"><SignalTag sig={sig} inCorridor={corr} /> <BuildupPill value={pe.buildup} side="PE" /></td><td>{oiTxt(pe)}</td><td><Ltp leg={pe} deep={deepP} /></td></tr>;
                  if (side === 'CALLS') return <tr key={k} className={k === atmStrike ? s.atmRow : undefined}><td><Ltp leg={ce} deep={deepC} /></td><td>{oiTxt(ce)}</td>
                    <td className="left"><SignalTag sig={sig} inCorridor={corr} /> <BuildupPill value={ce.buildup} side="CE" /></td><td className="center"><strong>{fmtStrike(k)}</strong> {tags}</td></tr>;
                  return <tr key={k} className={k === atmStrike ? s.atmRow : undefined}><td>{metricCell(metric, ce, sig, corr, deepC, 'CE')}</td>
                    <td className="center"><strong>{fmtStrike(k)}</strong> {tags}{corr && sig ? <div><SignalTag sig={sig} inCorridor /></div> : null}</td>
                    <td className="left">{metricCell(metric, pe, sig, corr, deepP, 'PE')}</td></tr>;
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <p className={s.caveat}>OI in units (contracts × lot size). OI change is against the previous session&apos;s close. Build-up = the service&apos;s price-vs-OI quadrant (a label, not an observed trade).</p>
    </Panel>
  );
}

export default function OptionChainTab({ symbols, chains, atm, session, now }) {
  const [active, setActive] = useState(symbols[0]);
  const i = Math.max(0, symbols.indexOf(active));
  const sym = symbols.includes(active) ? active : symbols[0];
  return <ChainView symbols={symbols} active={sym} setActive={setActive} chain={chains[i] || {}} atm={atm} session={session} now={now} />;
}
