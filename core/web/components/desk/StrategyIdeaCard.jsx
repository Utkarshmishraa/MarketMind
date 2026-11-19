'use client';
// T-4070 (owner 17 Nov 2026): a Strategy idea explains itself, top to bottom: its name in market words, one sentence on what
// it earns and loses on, why it was proposed now, the payoff at expiry (the shared payoff chart), the legs, the money (an
// uncapped loss said in words), what could go wrong, the exit plan, the evidence and one button, "Add to my basket".
// The basket is a saved plan inside MarketMind (the ideas service's strategy-basket route): nothing here contacts the broker
// or places, changes or cancels an order. Every figure and sentence comes from the service (card.sections): this file only
// lays them out; a read-only screen (a tester's, another machine's) shows no button.
import {useEffect, useState} from 'react';
import PayoffChart from '@/components/trades/strategies/PayoffChart';
import {isTrustedAppHostname} from '@/lib/backend-transport';
import {deskApi} from '@/lib/desk-shared';
import {exactMoney, fixed} from '@/lib/ui-core/money.js';
import styles from './DeskView.module.css';

/** The basket's address through the app's ideas proxy (the one rule of lib/desk-shared). */
export const basketUrl = () => deskApi('/strategy-basket');

async function addToBasket(alertId) {
  const r = await fetch(basketUrl(), {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({alert_id: alertId})});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
  return d;
}

/** "Max loss ₹5,000" or "not capped" in words; the same for the profit. */
export const capText = value => (typeof value === 'number' ? exactMoney(value, {digits: 0}) : 'not capped');

/** The legs as one plain line each: "Buy 1 lot (75) 25,000 Call at ₹120.00 · quoted 10:00:02". */
export function legText(leg) {
  const lots = Number(leg.lots);
  const count = `${fixed(lots, Number.isInteger(lots) ? 0 : 2)} lot${lots === 1 ? '' : 's'}`;
  const kind = leg.type === 'CE' ? 'Call' : 'Put';
  return `${leg.side} ${count} (${leg.quantity}) ${fixed(leg.strike, 0)} ${kind} at ${exactMoney(leg.price)}${leg.quoted_at ? ` · quoted ${leg.quoted_at}` : ''}`;
}

/** The money block as the lines it shows (tested without a screen). */
export function moneyLines(m) {
  if (!m) return [];
  const out = [`${m.net === 'credit' ? 'You receive' : 'You pay'} ${exactMoney(m.net_rupees, {digits: 0})} now`,
    `Most you can lose: ${capText(m.max_loss)}`, `Most you can earn: ${capText(m.max_profit)}`];
  out.push(m.margin != null ? `Margin Kite asks: ${exactMoney(m.margin, {digits: 0})} (not the same as the most you can lose)`
    : `Margin: ${m.margin_note || 'not read'}`);
  if (m.share_of_room_pct != null) out.push(`The most you can lose is ${m.share_of_room_pct}% of today's room left`);
  return out;
}

export default function StrategyIdeaCard({strategy, alertId = null, send = addToBasket, readOnly: readOnlyProp = null}) {
  const [readOnly, setReadOnly] = useState(readOnlyProp ?? true);
  const [state, setState] = useState('');
  useEffect(() => { if (readOnlyProp == null) setReadOnly(!isTrustedAppHostname(window.location.hostname)); }, [readOnlyProp]);
  if (!strategy) return null;
  const s = strategy;
  const add = async () => {
    setState('Saving…');
    try { const r = await send(alertId); setState(r.already ? 'Already in your basket.' : 'Added to your basket.'); }
    catch (e) { setState(`Not saved: ${e?.message || 'no answer'}`); }
  };
  return <div data-testid="strategy-idea-card" className={styles.rowCase}>
    <h3>{s.name} <span className="ui-chip" data-tone="info">{s.label}</span></h3>
    <p data-testid="strategy-earns"><strong>{s.earns_loses}</strong></p>
    <p className={styles.dim}>{s.what_it_is}</p>
    <h4>Why now</h4>
    <p data-testid="strategy-why-now">{s.why_now}</p>
    <h4>What it pays at expiry</h4>
    {s.payoff ? <PayoffChart curve={s.payoff.points} breakevens={s.payoff.breakevens || []} spot={s.payoff.spot} /> : <p className={styles.dim}>No payoff picture: a figure is not held.</p>}
    <h4>The legs</h4>
    <ul data-testid="strategy-legs" className={styles.whyList}>{(s.legs || []).map((l, i) => <li key={`${l.name || i}`}>{legText(l)}</li>)}</ul>
    <h4>The money</h4>
    <ul data-testid="strategy-money" className={styles.whyList}>{moneyLines(s.money).map(l => <li key={l}>{l}</li>)}</ul>
    <h4>What could go wrong</h4>
    <ul data-testid="strategy-risks" className={styles.whyList}>{(s.risks || []).map(l => <li key={l}>{l}</li>)}</ul>
    <h4>Exit plan</h4>
    <ul data-testid="strategy-exit" className={styles.whyList}>{(s.exit_plan || []).map(l => <li key={l}>{l}</li>)}</ul>
    <h4>Evidence</h4>
    <p data-testid="strategy-evidence">{s.evidence?.words || 'Not tested yet.'}</p>
    <p className={styles.dim}>{s.never_an_order}</p>
    {alertId && !readOnly ? <p><button type="button" className="ui-btn" data-testid="add-to-basket" onClick={add}>Add to my basket</button>
      {state ? <span role="status" className={styles.dim}> {state}</span> : null}</p> : null}
  </div>;
}
