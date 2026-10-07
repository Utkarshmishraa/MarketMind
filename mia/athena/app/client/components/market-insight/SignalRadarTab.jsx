'use client';
import { useState } from 'react';
import s from './MarketInsight.module.css';
import AtmSignalsTable from './AtmSignalsTable';
import { BtnGroup, DataStateBar, Dial, Panel, Pill, Stat } from './ui';
import { DASH, enumLabel, fixed, isNum, price, rupees } from './lib/format';
import { AGREEMENT_LABEL, AGREEMENT_NOTE, DECISION_SUPPORT, RULE_MATCH } from './lib/labels';

// Original signal_radar.js (SIGNAL RADAR & TRADE GUIDE): the ATM ± 2 table on top, then per symbol: regime banner,
// confluence score dial, direction, state, four factor bars, strategy mode tabs (top pick / seller / buyer), the
// strategy card and the context box. T-372 wording: the banner's "CERTAINTY %" is the service's agreement index
// (market_certainty_pct is only an alias of it), "AI top pick" is the highest-scoring rule match, POP is a
// risk-neutral model value. Strategies are decision support, never orders.

const FACTORS = [['positioning_score', 'Positioning', 'positioning'], ['price_action_score', 'Price action', 'price_action'],
  ['wall_proximity_score', 'Wall proximity', 'wall_proximity'], ['straddle_decay_score', 'Straddle decay', 'straddle_decay']];

/** Which strategy the card shows for a mode; the TOP mode follows the service's regime. */
export function pickStrategy(sig, mode) {
  const regime = sig?.active_regime;
  if (mode === 'SELLER') return { kind: 'SELLER', strat: sig?.seller_strategy, status: sig?.seller_strategy_status };
  if (mode === 'BUYER') return { kind: 'BUYER', strat: sig?.buyer_strategy, status: sig?.buyer_strategy_status };
  return regime === 'BUYER_REGIME'
    ? { kind: 'BUYER', strat: sig?.buyer_strategy, status: sig?.buyer_strategy_status }
    : { kind: 'SELLER', strat: sig?.seller_strategy, status: sig?.seller_strategy_status };
}

export function SellerCard({ strat, status }) {
  if (!strat || !strat.name) return <p className={s.watch}>{status || 'No seller strategy from the service yet.'}</p>;
  return (
    <div className={s.column}>
      <div className={s.colTitle}>🛡️ {strat.name}
        <Pill tone="watch" title={`Basis ${strat.pop_basis || 'RISK_NEUTRAL_LOGNORMAL'}: not a forecast`}>Model POP (risk-neutral): {fixed(strat.probability_of_profit_pct, 1)}%</Pill></div>
      <div className={s.small}>{strat.action}</div>
      <div className={s.stats}>
        <Stat label="Net credit (max profit)" tone="bull" value={`${fixed(strat.net_credit_pts, 2)} pts`} sub={`(${rupees(strat.net_credit_inr)} per lot)`} />
        <Stat label="Safety cushion (reference, not protection)" value={strat.safety_cushion || DASH} />
        <Stat label="Daily theta decay (model)" tone="bull" value={`${rupees(strat.daily_theta_decay_inr)} / day`} sub={strat.theta_basis} />
        <Stat label="Max risk (defined)" tone="bear" value={`${rupees(strat.max_risk_inr)} / lot`} sub={Array.isArray(strat.breakevens) ? `Breakevens ${strat.breakevens.join(' – ')}` : undefined} />
      </div>
      {strat.legs ? <div className={`${s.tiny} ${s.muted}`}>Legs: {Object.entries(strat.legs).map(([n, l]) => `${enumLabel(n)} ${l.strike} ${l.side} @ ${rupees(l.ltp)} (bid ${rupees(l.bid)} / ask ${rupees(l.ask)}, IV ${fixed(l.iv, 1)})`).join(' · ')}</div> : null}
      <div className={s.rules}>
        <span>🎯 <strong>Target exit:</strong> {strat.target_rule || DASH}</span>
        <span>🛑 <strong>Stop loss:</strong> {strat.stop_loss_rule || DASH}</span>
        <span>💡 {strat.seller_rationale || DASH}</span>
      </div>
    </div>
  );
}

export function BuyerCard({ strat, status }) {
  if (!strat || !strat.name) return <p className={s.watch}>{status || 'No buyer strategy from the service yet.'}</p>;
  return (
    <div className={s.column}>
      <div className={s.colTitle}>🚀 {strat.name} <Pill>R : R = {strat.risk_reward_ratio || DASH}</Pill></div>
      <div className={s.small}>{strat.action}</div>
      <div className={s.stats}>
        <Stat label="Entry zone (LTP)" value={strat.entry_zone || rupees(strat.ltp)} />
        <Stat label="Delta (Black-Scholes, recorded IV)" value={isNum(strat.delta) ? Math.abs(strat.delta).toFixed(2) : DASH} sub={strat.delta_basis} />
        <Stat label="Target 1 (fixed % rule)" tone="bull" value={strat.target1 || DASH} />
        <Stat label="Stop loss (fixed % rule)" tone="bear" value={strat.stop_loss || DASH} />
      </div>
      <div className={s.rules}>
        <span>🏁 <strong>Target 2 (runner):</strong> {strat.target2 || DASH}</span>
        <span>⚡ <strong>Catalyst (strongest components):</strong> {strat.catalyst || DASH}</span>
        <span>💡 {strat.buyer_rationale || DASH}</span>
        {isNum(strat.daily_theta_decay_inr) ? <span>Model decay {rupees(strat.daily_theta_decay_inr)} / day per lot</span> : null}
      </div>
    </div>
  );
}

export function SignalBlock({ symbol, sig, spot, error, loading, session, now }) {
  const [mode, setMode] = useState('TOP');
  const d = sig || {};
  const dir = d.direction;
  const tone = dir === 'BULLISH' ? 'bull' : dir === 'BEARISH' ? 'bear' : undefined;
  const seller = d.active_regime !== 'BUYER_REGIME';
  const agreement = isNum(d.agreement_index) ? d.agreement_index : null;   // never the certainty alias under another name
  const pick = pickStrategy(d, mode);
  const weights = d.factor_notes?.weights_pct || d.weights?.groups || {};
  const title = mode === 'SELLER' ? 'Option seller strategy (decay rule)' : mode === 'BUYER' ? 'Option buyer strategy (momentum rule)'
    : `Highest-scoring rule match: ${pick.kind === 'BUYER' ? 'buyer' : 'seller'} side`;
  return (
    <div className={s.column}>
      <div className={s.colHead}>
        <span className={s.colTitle}>⚡ {symbol} signal &amp; trade radar</span>
        <span className={`${s.mono} ${s.small}`}>SPOT: {price(spot, 1)}</span>
      </div>
      <DataStateBar data={sig} error={error} loading={loading} session={session} now={now} />
      <Panel title={`${seller ? '🛡️' : '🚀'} ${d.regime_title || 'Regime not reported'}`}
        actions={<Pill tone="watch" title={d.agreement_note || AGREEMENT_NOTE}>{AGREEMENT_LABEL}: {agreement === null ? DASH : `${Math.round(agreement)} / 100`}</Pill>}>
        <p className={s.small}>{d.regime_description || DASH}</p>
        <p className={s.caveat}>{d.agreement_note || AGREEMENT_NOTE}</p>
      </Panel>
      <Panel title="Confluence score & radar">
        <Dial value={d.confluence_score} label="score / 100 (uncalibrated)" tone={tone} />
        <div style={{ textAlign: 'center' }}>
          <Pill tone={tone || 'watch'}>{dir || 'NO DIRECTION'} {dir === 'BULLISH' ? '▲' : dir === 'BEARISH' ? '▼' : '◆'}</Pill>
          <div className={s.small}>STATE: <strong>{d.operational_state || DASH}</strong></div>
        </div>
        {FACTORS.map(([key, label, wkey]) => {
          const v = d.factors?.[key];
          return (
            <div key={key} className={s.factor}>
              <div className={s.colHead}><span className={s.tiny}>{label}{isNum(weights[wkey]) ? ` (${weights[wkey]}%)` : ''}</span><span className={`${s.mono} ${s.tiny}`}>{isNum(v) ? `${v} / 100` : DASH}</span></div>
              <div className={s.factorBar}><div className={s.factorFill} style={{ width: `${isNum(v) ? Math.max(0, Math.min(100, v)) : 0}%` }} /></div>
            </div>
          );
        })}
        {d.factor_notes?.scores ? <p className={s.caveat}>{d.factor_notes.scores}</p> : null}
      </Panel>
      <Panel title={title} actions={<Pill>LOT: {d.lot_size ?? DASH} QTY</Pill>}>
        <BtnGroup label={`${symbol} strategy mode`} value={mode} onChange={setMode}
          options={[['TOP', 'Top rule match'], ['SELLER', 'Option seller (decay)'], ['BUYER', 'Option buyer (momentum)']]} />
        {pick.kind === 'SELLER' ? <SellerCard strat={pick.strat} status={pick.status} /> : <BuyerCard strat={pick.strat} status={pick.status} />}
        <div className={s.rules}>
          <span><strong>Market regime:</strong> {enumLabel(d.active_regime)}</span>
          <span><strong>{AGREEMENT_LABEL}:</strong> {agreement === null ? DASH : `${Math.round(agreement)} / 100`} (not a confidence)</span>
          <span><strong>Execution note:</strong> {pick.kind === 'SELLER' ? 'Earns decay only if the market stays flat or drifts slightly.' : 'Needs a move large enough to outpace daily theta.'}</span>
          {d.lot_size_source ? <span className={s.muted}>Lot size from {d.lot_size_source}</span> : null}
        </div>
        <p className={s.caveat}>{RULE_MATCH}. {DECISION_SUPPORT}</p>
      </Panel>
    </div>
  );
}

export default function SignalRadarTab({ symbols, signals, oi, atm, session, now, onOpenChart }) {
  return (
    <div className={s.column}>
      <AtmSignalsTable {...atm} session={session} now={now} onOpenChart={onOpenChart} initialSymbol={symbols[0]} />
      <div className={s.dual}>
        {symbols.map((sym, i) => (
          <SignalBlock key={sym} symbol={sym} sig={signals[i]?.data} error={signals[i]?.error} loading={signals[i]?.loading}
            spot={oi[i]?.data?.spot_price ?? signals[i]?.data?.spot_price} session={session} now={now} />
        ))}
      </div>
    </div>
  );
}
