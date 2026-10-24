'use client';
// T-1448 (owner 23 Oct): the day's NIFTY plan stays on the Dashboard all session. The Morning brief leaves at the open
// and the 09:30 INDEX_PLAN row lapses at its window close (approval_lapse rule, config/ideas.yaml), so this card shows
// the premarket-plan `session_plan` read model in every phase: the bias, when the plan was set, its levels and contracts,
// and after the window closes "window closed HH:MM" while the levels stay readable. Display only: the service decides the
// status and the close time; nothing here is a signal, an approval or an order.
// T-1445: no ticking age. The bias says "STALE · N min" only when the service marks it stale.
import styles from './NiftyPlanCard.module.css';
import {Bias, Level} from './MorningBrief';
import {ageOf, durationText} from '@/lib/ui-core/age.js';
import {useAgeNow} from '@/components/ui';

const SOURCE = 'NIFTY plan (Orchestrator inbox)';
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const levelText = v => (num(v) === null ? null : v.toLocaleString('en-IN', {maximumFractionDigits: 2}));

/** Pure: the card's words from GET /premarket-plan `session_plan` and the page clock (fixed in tests). */
export function niftyPlanView(sessionPlan, now) {
  const sp = sessionPlan || null;
  const bias = sp?.bias || null;
  const age = bias?.stale && bias?.as_of ? ageOf({asOf: bias.as_of, now, staleAfterS: 1}) : null;
  const biasStale = bias?.stale ? (age && age.state === 'stale' ? `STALE · ${durationText(age.seconds)}` : 'STALE') : '';
  const t = sp?.today || null;
  const setAt = t?.set_at_ist ? `set ${t.set_at_ist} IST` : '';
  const status = !t ? '' : t.status === 'LAPSED' ? `window closed ${t.window_closes_ist || t.lapsed_at_ist || 'Not available'}`
    : t.status === 'PENDING' ? (t.window_closes_ist ? `window open until ${t.window_closes_ist}` : 'window open')
      : t.status === 'APPROVED' ? 'approved' : t.status === 'REJECTED' ? 'rejected' : String(t.status || '').toLowerCase();
  const lv = t?.levels || {};
  const stamp = t?.set_at_ist ? `${t.set_at_ist} IST` : 'Not available (set time not recorded)';
  const level = (label, value) => ({label, value, text: levelText(value), source: SOURCE, as_of: stamp, stale: false,
    reason: `${label} not in today's plan`});
  return {
    available: Boolean(t), reason: sp ? (sp.reason || '') : 'the premarket plan has no session plan',
    bias, biasStale, setAt, status, closed: t?.status === 'LAPSED',
    text: t?.text || '',
    above: t ? level('bullish above', lv.bullish_above) : null,
    below: t ? level('bearish below', lv.bearish_below) : null,
    upside: (lv.upside || []).map(levelText).filter(Boolean),
    downside: (lv.downside || []).map(levelText).filter(Boolean),
    contracts: ['CE', 'PE'].map(side => ({side, label: t?.contracts?.[side]?.label || '', lot: t?.contracts?.[side]?.lot_size ?? null,
      reason: t?.contract_reasons?.[side] || ''})).filter(c => c.label || c.reason),
    history: (sp?.history || []).map(h => ({session: h.session, setAt: h.set_at_ist ? `set ${h.set_at_ist}` : '',
      status: h.status === 'LAPSED' ? `closed ${h.window_closes_ist || h.lapsed_at_ist || ''}`.trim() : String(h.status || '').toLowerCase(),
      above: levelText(h.levels?.bullish_above), below: levelText(h.levels?.bearish_below)})),
  };
}

export function PlanHistory({history}) {
  if (!history.length) return <p className="ui-state">No earlier NIFTY plans recorded.</p>;
  return <ul className={styles.history} data-testid="nifty-plan-history">{history.map(h => <li key={h.session}>
    <span>{h.session}</span><span>{h.setAt}</span><strong>above {h.above || 'Not available'} · below {h.below || 'Not available'}</strong><span>{h.status}</span>
  </li>)}</ul>;
}

export default function NiftyPlanCard({sessionPlan, full = false}) {
  const now = useAgeNow();
  const v = niftyPlanView(sessionPlan, now);
  return (
    <section className={styles.card} data-testid="nifty-plan" data-closed={v.closed || undefined} aria-label="NIFTY plan today">
      <Bias bias={v.bias} testid="nifty-plan-bias">
        {v.biasStale ? <small className={styles.stale} data-testid="nifty-plan-bias-age">{v.biasStale}</small> : null}
      </Bias>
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
      {full ? <><h3 className={styles.h3}>Last sessions</h3><PlanHistory history={v.history} /></> : null}
      <small className={styles.note}>Levels from the 09:30 plan; context, not a signal · never an order</small>
    </section>
  );
}
