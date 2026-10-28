'use client';
// T-1448 (owner 23 Oct): the day's NIFTY plan stays on the Dashboard all session. The Morning brief leaves at the open
// and the 09:30 INDEX_PLAN row lapses at its window close (approval_lapse rule, config/ideas.yaml), so this card shows
// the premarket-plan `session_plan` read model in every phase: the bias, when the plan was set, its levels and contracts,
// and after the window closes "window closed HH:MM" while the levels stay readable. Display only: the service decides the
// status and the close time; nothing here is a signal, an approval or an order.
// T-1445: no ticking age. The bias says "STALE · N min" only when the service marks it stale.
import styles from './NiftyPlanCard.module.css';
import {Bias, Level} from './MorningBrief';
import {biasStale, historyStatus, planLevel as levelText, planStatus} from '@/lib/ui-core/nifty-plan.js';
import {useAgeNow} from '@/components/ui';

const SOURCE = 'Orchestrator inbox';   // said in words by the shared map (lib/ui-core/plain-words.js)

/** Pure: the card's words from GET /premarket-plan `session_plan` and the page clock (fixed in tests). */
export function niftyPlanView(sessionPlan, now) {
  const sp = sessionPlan || null;
  const bias = sp?.bias || null;
  const t = sp?.today || null;
  const setAt = t?.set_at_ist ? `set ${t.set_at_ist} IST` : '';
  const status = planStatus(t);   // T-1528: the same words as the Desk's NIFTY drawer (lib/ui-core/nifty-plan.js)
  const lv = t?.levels || {};
  const stamp = t?.set_at ? t.set_at : null;   // T-1943: an ISO time (said as IST HH:MM) or "not read yet"
  const level = (label, value) => ({label, value, text: levelText(value), source: SOURCE, as_of: stamp, stale: false,
    reason: `${label} not in today's plan`});
  return {
    available: Boolean(t), reason: sp ? (sp.reason || '') : 'the premarket plan has no session plan',
    bias, biasStale: biasStale(bias, now), setAt, status, closed: t?.status === 'LAPSED',
    text: t?.text || '',
    above: t ? level('bullish above', lv.bullish_above) : null,
    below: t ? level('bearish below', lv.bearish_below) : null,
    upside: (lv.upside || []).map(levelText).filter(Boolean),
    downside: (lv.downside || []).map(levelText).filter(Boolean),
    contracts: ['CE', 'PE'].map(side => ({side, label: t?.contracts?.[side]?.label || '', lot: t?.contracts?.[side]?.lot_size ?? null,
      reason: t?.contract_reasons?.[side] || ''})).filter(c => c.label || c.reason),
    history: (sp?.history || []).map(h => ({session: h.session, setAt: h.set_at_ist ? `set ${h.set_at_ist}` : '',
      status: historyStatus(h),
      above: levelText(h.levels?.bullish_above), below: levelText(h.levels?.bearish_below)})),
  };
}

export function PlanHistory({history}) {
  if (!history.length) return <p className="ui-state">No earlier NIFTY plans recorded.</p>;
  return <ul className={styles.history} data-testid="nifty-plan-history">{history.map(h => <li key={h.session}>
    <span>{h.session}</span><span>{h.setAt}</span><strong>above {h.above || 'Not available'} · below {h.below || 'Not available'}</strong><span>{h.status}</span>
  </li>)}</ul>;
}

/** T-1944 (lead decision 26 Oct): ONE pre-market home, the Dashboard Morning brief. While the brief is on the page
 * (`briefShown`) the market bias is there only and this card links to it; in the session (the brief has left) the bias
 * is shown here, so it is never on screen twice. */
export function BriefLink() {
  const go = () => document.querySelector('[data-card="brief"]')?.scrollIntoView({block: 'start'});
  return <p className={styles.meta} data-testid="nifty-plan-brief-link">Market bias and the day's overview:{' '}
    <button type="button" className="ui-btn" onClick={go}>Morning brief</button></p>;
}

export default function NiftyPlanCard({sessionPlan, briefShown = false}) {
  const now = useAgeNow();
  const v = niftyPlanView(sessionPlan, now);
  return (
    <section className={styles.card} data-testid="nifty-plan" data-closed={v.closed || undefined} aria-label="NIFTY plan today">
      {briefShown ? <BriefLink /> : <Bias bias={v.bias} testid="nifty-plan-bias">
        {v.biasStale ? <small className={styles.stale} data-testid="nifty-plan-bias-age">{v.biasStale}</small> : null}
      </Bias>}
      <div className={styles.plan}>
        {v.available ? <>
          <p className={styles.meta}><span data-testid="nifty-plan-set">{v.setAt}</span>
            <span className={styles.status} data-testid="nifty-plan-status" data-closed={v.closed || undefined}>{v.status}</span></p>
          {v.text ? <p className={styles.text} data-testid="nifty-plan-text">{v.text}</p> : null}
          <Level value={v.above} />{v.upside.length ? <small className={styles.path}>then {v.upside.join(' → ')}</small> : null}
          <Level value={v.below} />{v.downside.length ? <small className={styles.path}>then {v.downside.join(' → ')}</small> : null}
          {v.contracts.map(c => <small key={c.side} className={styles.path}>{c.side}: {c.label ? `${c.label}${c.lot ? ` (lot ${c.lot})` : ''}` : c.reason}</small>)}
        </> : <p data-testid="nifty-plan-status">Not available ({v.reason ||'no NIFTY plan recorded today'})</p>}
      </div>
      <small className={styles.note}>Levels from the 09:30 plan; context, not a signal · never an order</small>
    </section>
  );
}
