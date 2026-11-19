'use client';
// Owner 9 Nov 2026 ("refactor, not change"): the bodies of the selected idea's served case cards (core/ideas/
// idea_detail.py builds every word): Decision (the verdict, when it lapses, the four plain questions and the idea's own
// lines), Trade levels, Exit liquidity, Against the plan, Past results and This idea's alerts. The drawing is the old
// Desk's (components/desk/deskCards.jsx decisionBody / levelsBody / eventsBody before the 8 Nov rebuild).
// Presentation only: nothing here approves, sizes or orders anything.
import EmptyState from '@/components/ui/EmptyState';
import FactRows from '@/components/ui/FactRows';
import {istClock} from '@/lib/ist-format';
import styles from './Case.module.css';

const facts = rows => (rows || []).map(r => ({key: r.key, label: r.label, value: r.sub ? `${r.value} (${r.sub})` : r.value,
  tone: r.tone || 'calm'}));

export function DecisionBody({card}) {
  return <div className={styles.facts} data-testid="decision-card">
    <p className={styles.notice} data-tone={card.verdict?.tone} data-testid="decision-verdict">{card.verdict?.text}</p>
    {card.lapse ? <p className={styles.state} data-testid="decision-expiry">{card.lapse}</p> : null}
    {card.answers?.length ? <ul className={styles.plainlist} data-testid="plain-card">
      {card.answers.map(a => <li key={a.id || a.question} className={styles.plainq} data-q={a.id} data-tone={a.tone} title={`${a.question} ${a.text}`}>
        <i className={styles.dot} data-tone={a.tone} /><span className={styles.plainqq}>{a.question}</span><span className={styles.plaina}>{a.text}</span>
      </li>)}</ul> : null}
    {(card.notes || []).map(n => <p key={n.text} className={n.tone === 'act' ? styles.note : styles.state} data-testid="decision-note">{n.text}</p>)}
  </div>;
}

export function LevelsBody({card, chart = null}) {
  return <>
    {/* the one key-value row (components/ui/FactRows), as the other case cards */}
    <FactRows rows={facts(card.rows)} label="Trade levels" testId="levels-card" />
    {card.text ? <p className={styles.state} data-testid="levels-paper">{card.text}</p> : null}
    <p className={styles.label}>{card.note}</p>
    {chart}
  </>;
}

export function ExitBody({card}) {
  return <div className={styles.facts}>
    <p className={card.tone === 'act' ? styles.note : styles.state} data-testid="exit-verdict">{card.text}</p>
    <FactRows rows={facts(card.rows)} label="Exit liquidity" testId="thin-exit-facts" />
  </div>;
}

export function PlanBody({card}) {
  return <p className={styles.notice} data-testid="against-plan" data-state={card.state}>{card.text}</p>;
}

export function PastBody({card}) {
  return <div className={styles.facts}>
    <p className={card.tone === 'ok' ? styles.notice : styles.note} data-testid="past-results">{card.text}</p>
    <FactRows rows={facts(card.rows)} label="Past results" />
    {card.edge ? <p className={styles.state} data-testid="edge-record" data-state={card.edge.state} data-grade={card.edge.grade || ''}
      title={card.edge.label}>{card.edge.text}{card.edge.state === 'OK' ? ' Research, UNCALIBRATED.' : ''}</p> : null}
    <p className={styles.label}>Advice only: never a block.</p>
  </div>;
}

export function EventsBody({card}) {
  const items = card.items || [];
  if (!items.length) return <EmptyState title="No alerts on this idea yet." reason="Alerts appear here when this idea meets an alert condition." today />;
  return <ol className={styles.events} data-testid="idea-events">{items.map((i, k) => <li key={k}>
    <span className={styles.tm}>{istClock(i.at)}</span><span className={styles.glyph} data-tier={i.tier} /><span>{i.text}</span>
  </li>)}</ol>;
}

export const BODIES = Object.freeze({decision: DecisionBody, levels: LevelsBody, 'exit-liquidity': ExitBody, plan: PlanBody,
  past: PastBody, events: EventsBody});
