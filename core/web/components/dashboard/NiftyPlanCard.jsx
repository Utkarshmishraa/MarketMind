'use client';
// T-1448 / T-2507 (design 8.2: "NIFTY plan: two levels, where price is against them, at most 3 lines"): the day's NIFTY
// plan on the Dashboard all session, from the premarket-plan `session_plan` read model. The face says the bullish and
// the bearish level and where NIFTY is against them; the status, set time, next levels, contracts and earlier plans are
// in the drawer (drawerTiles niftyPlanTiles + PlanHistory). The market trend is the KPI strip's. Display only: the
// service decides the status; nothing here is a signal, an approval or an order.
import styles from './NiftyPlanCard.module.css';
import {historyStatus, planLevel as levelText, planLevels, planSide, planStatus, PLAN_SIDE_WORDS} from '@/lib/ui-core/nifty-plan.js';

export const GAP_DAY_WORDS = 'Gap day: no tested plan (the gap-day backtest found none that passes)';

/** Pure: the plan's words from GET /premarket-plan `session_plan` and the NIFTY index price (null: not said). */
export function niftyPlanView(sessionPlan, niftyLast = null) {
  const sp = sessionPlan || null;
  const t = sp?.today || null;
  const lv = t?.levels || {};
  const levels = planLevels(t);
  const side = planSide(levels, niftyLast);
  // owner 5 Nov 11:05 (gap day: band CROSSED): when the service says why the plan has no levels, the face says it, and
  // the drawer's level tiles give the same reason (T-2881), never "not in today's plan"
  // T-2966: the 5 Nov gap-day backtest (32 pre-registered plans, holdout read once) found no plan that passes, so a
  // crossed day also says there is no tested gap-day plan, instead of leaving the bias empty
  const crossed = t && t.band === 'CROSSED' && lv.bullish_above == null && lv.bearish_below == null
    ? [String(t.text || ''), GAP_DAY_WORDS].filter(Boolean).join(' · ') : '';
  return {
    available: Boolean(t), reason: sp ? (sp.reason || '') : 'the premarket plan has no session plan',
    setAt: t?.set_at_ist ? `set ${t.set_at_ist} IST` : '', status: planStatus(t), closed: t?.status === 'LAPSED',
    above: t ? {text: levelText(lv.bullish_above), reason: crossed || 'bullish above not in today\'s plan'} : null,
    below: t ? {text: levelText(lv.bearish_below), reason: crossed || 'bearish below not in today\'s plan'} : null,
    where: side ? PLAN_SIDE_WORDS[side] : '', side, crossed,
    upside: (lv.upside || []).map(levelText).filter(Boolean),
    downside: (lv.downside || []).map(levelText).filter(Boolean),
    contracts: ['CE', 'PE'].map(c => ({side: c, label: t?.contracts?.[c]?.label || '', lot: t?.contracts?.[c]?.lot_size ?? null,
      reason: t?.contract_reasons?.[c] || ''})).filter(c => c.label || c.reason),
    history: (sp?.history || []).map(h => ({session: h.session, setAt: h.set_at_ist ? `set ${h.set_at_ist}` : '',
      status: historyStatus(h),
      above: levelText(h.levels?.bullish_above), below: levelText(h.levels?.bearish_below),
      // T-3030: a past plan without levels says the served reason (a gap day: band CROSSED), never "Not available"
      reason: h.levels_reason || (h.band === 'CROSSED' ? String(h.text || '') : '') || 'no levels stored with this plan'})),
  };
}

export function PlanHistory({history}) {
  if (!history.length) return <p className="ui-state">No earlier NIFTY plans recorded.</p>;
  return <ul className={styles.history} data-testid="nifty-plan-history">{history.map(h => <li key={h.session}>
    <span>{h.session}</span><span>{h.setAt}</span><strong>{h.above || h.below ? `above ${h.above || `not set (${h.reason})`} · below ${h.below || `not set (${h.reason})`}` : h.reason}</strong><span>{h.status}</span>
  </li>)}</ul>;
}

/** The card face: at most three lines (bullish level, bearish level, where NIFTY is). */
export default function NiftyPlanCard({view}) {
  if (!view.available) return <p className="ui-state" data-testid="nifty-plan-status">Not available ({view.reason || 'no NIFTY plan recorded today'})</p>;
  return (
    <div className={styles.plan} data-testid="nifty-plan" data-closed={view.closed || undefined}>
      {view.crossed ? <p className={styles.line} data-testid="nifty-plan-crossed">{view.crossed}</p> : <>
      <p className={styles.line} data-testid="nifty-plan-above">Bullish above <strong>{view.above.text || `not set (${view.above.reason})`}</strong></p>
      <p className={styles.line} data-testid="nifty-plan-below">Bearish below <strong>{view.below.text || `not set (${view.below.reason})`}</strong></p>
      {view.where ? <p className={styles.line} data-testid="nifty-plan-where" data-side={view.side}>{view.where}</p> : null}
      </>}
    </div>
  );
}
