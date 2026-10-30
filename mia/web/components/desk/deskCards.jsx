'use client';
// T-1574: the case file's cards for the shared card grid (components/ui/CardGrid: each card as tall as its content,
// folds and reorders per viewer, T-2114 / T-2115; the title opens the drawer). One card per thing a trader reads, in the Desk's order (desk-view.js
// CARD_ORDER; a card with its own action right after Levels, T-1048): Levels (desk-view levelsCardOf), Four questions and
// Money (desk-model plainOf), each case step that applies (desk-view factCards on desk-model caseSteps: Alert, Idea,
// Evidence, Risk and size, Decision, My trade, Outcome), the AI note (desk-ai), your process note (T-1657), this row's events (desk-model caseEvents)
// and how the engine ranked the idea. Facts only from the model; this file draws them.
import FactRows from '@/components/ui/FactRows';
import {factLabel, factValue} from '@/lib/ui-core/fact-format.js';
import {M, V, F} from './desk-core';
import {Chip} from './DeskList';
import StepActions from './StepActions';
import AiNote from './AiNote';
import MarketContextCard, {CONTEXT_TITLE} from './MarketContextCard';
import ProcessNote, {PROCESS_TITLE} from './ProcessNote';
import {CardChartButton} from './DeskChart';
import styles from './Desk.module.css';

const text = s => (typeof s === 'string' ? factValue(s) : s);
const rows = list => list.map(r => ({key: r.key, label: factLabel(r.label), value: text(r.value), tone: r.tone || 'calm', hint: r.tip && r.tip !== r.value ? text(r.tip) : undefined}));

function levelsBody(L, row, test) {
  return <><ul className={styles.moneylist} data-testid="levels-card">
    {L.rows.map(r => <li key={r.key} className={styles.money} data-tone={r.tone || undefined} data-level={r.key}>
      <span className={styles.moneyk}>{r.label}</span>
      <span className={styles.moneyv}>{text(r.value)}{r.sub ? <> <span className={styles.moneysub}>{text(r.sub)}</span></> : null}</span>
    </li>)}
  </ul><p className={styles.label}>{L.label}</p><CardChartButton row={row} test={test} /></>;
}

function plainBody(p) {
  return <><ul className={styles.plainlist} data-testid="plain-card">
    {p.answers.map(a => <li key={a.id} className={styles.plainq} data-q={a.id} data-tone={a.tone} title={a.basis ? `${a.question} ${a.text} (${a.basis})` : `${a.question} ${a.text}`}>
      <i className={styles.dot} data-tone={a.tone} /><span className={styles.plainqq}>{a.question}</span><span className={styles.plaina}>{text(a.text)}</span>
    </li>)}
  </ul>{p.next ? <p className={styles.notice}>{text(p.next)}</p> : null}<p className={styles.label}>{p.label}</p></>;
}

function moneyBody(p) {
  const lines = p.rupeeLines && p.rupeeLines.length ? p.rupeeLines : [];
  return <><ul className={styles.moneylist} data-testid="money-card">
    {lines.length ? lines.map(([label, value, tone]) => <li key={label} className={styles.money} data-tone={tone}><span className={styles.moneyk}>{label}</span><span className={styles.moneyv}>{value}</span></li>)
      : <li className={styles.money}>Rupees not in this answer.</li>}
  </ul>{p.per ? <p className={styles.label}>{p.per}</p> : null}{p.lots ? <p className={styles.notice}>{p.lots}</p> : null}</>;
}

function stepBody(c, st, row, ctx) {
  return <div className={styles.facts} data-step={c.id} data-testid={`step-${c.id}`}>
    {c.face.length ? <FactRows rows={rows(c.face)} label={`${c.title}: facts`} /> : null}
    {c.id === 'decision' && (st.actions || []).length ? <p className={styles.state}>Monitor this idea / Reject in the case header · recorded only</p> : null}
    {c.id !== 'decision' ? <StepActions step={st} row={row} actions={ctx.actions} monitor={ctx.monitor} onOpenIdea={ctx.openIdea} /> : null}
    {/* T-1645: the old Desk's Learn mode (desk-v2.js: one explanation line per case step), from the header's one Learn switch */}
    {ctx.learn && M.STEP_LEARN[c.id] && !st.na ? <p className={styles.learn} data-testid="learn-line">{M.STEP_LEARN[c.id]}</p> : null}
  </div>;
}
function stepFull(c) {
  // T-1607: a step with notes and no detail groups (the Decision card: why approving needs a written reason) shows its
  // notes in its details, as the old Desk's card info button did; before, they were dropped
  if (!c.groups.length) return c.tip ? <div className={styles.facts} data-testid="card-more-facts"><p className={styles.state}>{c.tip}</p></div> : null;
  return <div className={styles.facts} data-testid="card-more-facts">
    {c.groups.map(g => <section key={g.title}><h4>{g.title}</h4><FactRows rows={rows(g.rows)} label={g.title} /></section>)}
    {c.tip ? <p className={styles.state}>{c.tip}</p> : null}
  </div>;
}

function eventsBody(items) {
  if (!items.length) return <p className={styles.state}>No events for this row yet.</p>;
  return <ol className={styles.events}>{items.map((i, k) => <li key={k}><span className={styles.tm}>{F.hhmm(i.at)}</span><span className={styles.glyph} data-tier={i.tier} /><span>{text(i.text)}</span></li>)}</ol>;
}

function scoreBody(s) {
  const n = v => (typeof v === 'number' && Number.isFinite(v));
  return <div data-testid="score-card">
    <p className={styles.state}>Ranking points {n(s.total) ? s.total.toFixed(1) : '—'} of 100: an ordering aid, not a rating and not advice</p>
    {s.parts.map(p => <div key={p.id} className={styles.scorerow} data-part={p.id}><span>{text(p.label)}</span>
      <span className={styles.scorebar}><i style={{width: `${n(p.max) && p.max > 0 ? Math.max(0, Math.min(100, (p.points / p.max) * 100)) : 0}%`}} /></span>
      <span>{n(p.points) ? p.points.toFixed(1) : '—'} / {p.max}</span></div>)}
    <p className={styles.state}>{text(s.basis || 'UNCALIBRATED weights')}</p>
  </div>;
}

/** The case cards (GridCard[]) for one selected row. ctx: {T, steps, glossary, isAcked, actions, monitor, openIdea, aiCore, test, readOnly, learn}. */
export function caseCards(row, ctx) {
  const {T, steps} = ctx;
  const out = [];
  const L = T ? V.levelsCardOf(T) : null;
  if (L) out.push({key: 'levels', card: {id: 'levels', title: 'Levels', body: levelsBody(L, row, ctx.test)}});
  const plain = row.kind === 'idea' ? M.plainOf(row.src, ctx.glossary) : null;
  if (row.hardToExit && Array.isArray(row.hardToExitFacts)) {
    out.push({key: 'exit-liquidity', card: {id: 'exit-liquidity', title: 'Exit liquidity', body: <FactRows rows={rows(row.hardToExitFacts)} label="Exit liquidity" testId="thin-exit-facts" />}});
  }
  if (T && plain) {
    out.push({key: 'plain', card: {id: 'plain', title: 'Four questions', body: plainBody(plain)}});
    out.push({key: 'money', card: {id: 'money', title: 'Money', body: moneyBody(plain)}});
  }
  const byId = new Map(steps.map(s => [s.id, s]));
  for (const c of V.factCards(steps, T)) {
    const st = byId.get(c.id);
    out.push({key: c.id, actionable: c.actionable, card: {id: c.id, title: c.title, chip: st.chip?.text ? <Chip text={text(st.chip.text)} tone={st.chip.tone} data-field="step-chip" /> : null,
      body: stepBody(c, st, row, ctx), full: stepFull(c)}});
  }
  out.push({key: 'ai', card: {id: 'ai', title: V.CARD_NAMES.ai, body: <AiNote core={ctx.aiCore} row={row} />}});
  out.push({key: 'context', card: {id: 'context', title: CONTEXT_TITLE, body: <MarketContextCard key={row.key} row={row} />}});   // T-1601
  // T-1657: the user's process note on the selected idea (not on TEST rows: replay ideas are not the user's trades)
  if (row.ideaId && !row.test && !ctx.test) out.push({key: 'process', card: {id: 'process', title: row.kind === 'ended' ? 'One lesson' : PROCESS_TITLE, body: <ProcessNote key={row.ideaId} ideaId={row.ideaId} readOnly={ctx.readOnly} save={ctx.actions.saveProcess} lessonOnly={row.kind === 'ended'} closeKind={row.idea?.approval?.close_kind} />}});
  out.push({key: 'events', card: {id: 'events', title: V.CARD_NAMES.events, body: eventsBody(M.caseEvents(row, ctx.isAcked))}});
  const sp = row.idea && row.idea.score_parts;
  if (sp && Array.isArray(sp.parts) && sp.parts.length) out.push({key: 'score', card: {id: 'score', title: V.CARD_NAMES.score, body: scoreBody(sp)}});
  const rank = x => { const i = V.CARD_ORDER.indexOf(x.key); return x.actionable && x.key !== 'levels' ? 0.5 : i < 0 ? V.CARD_ORDER.length : i; };
  return out.map((x, i) => ({...x, i})).sort((a, b) => rank(a) - rank(b) || a.i - b.i).map(x => x.card);
}
