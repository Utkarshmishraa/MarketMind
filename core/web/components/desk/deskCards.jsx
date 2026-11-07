'use client';
// T-1574: the case file's cards for the shared card grid (components/ui/CardGrid: each card as tall as its content,
// folds and reorders per viewer, T-2114 / T-2115; the title opens the drawer). T-2507 (design 8.2 Desk, owner 31 Oct
// 2026): an idea's case answers "take, watch or reject, and how big?" in urgency order: act now (Decision with the four
// answers folded in, Size), watch (Trade levels, Against the plan, Past results), information (Option strike context,
// This idea's alerts, AI note). How it was ranked and the idea's step facts (alert, idea, evidence, risk) are in the
// Decision card's drawer. An ended idea or a closed trade keeps its own step cards (Outcome). On a phone the case
// is Decision, Size and Trade levels only. Facts only from the model; this file draws them.
import EmptyState from '@/components/ui/EmptyState';
import Loading from '@/components/ui/Loading';
import FactRows from '@/components/ui/FactRows';
import {factLabel, factValue} from '@/lib/ui-core/fact-format.js';
import {roomToday} from '@/lib/room-today';
import {M, V, F, PLAN} from './desk-core';
import {Chip} from './DeskList';
import StepActions from './StepActions';
import AiNote from './AiNote';
import ProcessNote, {PROCESS_TITLE} from './ProcessNote';
import OptionWallsLine, {optionSubjectOf} from './OptionWallsLine';
import SizeCard from './SizeCard';
import {CardChartButton} from './DeskChart';
import {stageLineOf} from '@/components/backtesting/idea-type-stages';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {onListLine} from '@/lib/tomorrow-watchlist.js';
import styles from './Desk.module.css';

// T-2642 Part 8: where each case card's numbers come from (the one vocabulary)
const MODELLED = provenanceLabel('MODELLED_BACKTEST', 'backtest');
const liveOrReplay = (row, ctx) => provenanceLabel(row.test || ctx.test ? 'TEST DATA' : 'LIVE', 'market');

const text = s => (typeof s === 'string' ? factValue(s) : s);
const rows = list => list.map(r => ({key: r.key, label: factLabel(r.label), value: text(r.value), tone: r.tone || 'calm', hint: r.tip && r.tip !== r.value ? text(r.tip) : undefined}));

/** The kinds whose case answers take / watch / reject (an idea on the list, an approved idea waiting for your entry). */
const IDEA_KINDS = new Set(['idea', 'waiting']);
/** The cards a phone shows (design 8.4.10). */
export const PHONE_CARDS = Object.freeze(['decision', 'size', 'levels']);

function levelsBody(L, row, test) {
  return <><ul className={styles.moneylist} data-testid="levels-card">
    {L.rows.map(r => <li key={r.key} className={styles.money} data-tone={r.tone || undefined} data-level={r.key}>
      <span className={styles.moneyk}>{r.label}</span>
      <span className={styles.moneyv}>{text(r.value)}{r.sub ? <> <span className={styles.moneysub}>{text(r.sub)}</span></> : null}</span>
    </li>)}
  </ul><p className={styles.label}>{L.label}</p><CardChartButton row={row} test={test} /></>;
}

function stepBody(c, st, row, ctx) {
  return <div className={styles.facts} data-step={c.id} data-testid={`step-${c.id}`}>
    {c.face.length ? <FactRows rows={rows(c.face)} label={`${c.title}: facts`} /> : row.src?._detail === 'loading' ? <Loading label={`Loading ${c.title}`} lines={2} />
      : !(st.actions || []).length ? <EmptyState state="unavailable" title="No recorded facts" reason="This idea has not supplied facts for this step. They appear when its record is updated." /> : null}
    <StepActions step={st} row={row} actions={ctx.actions} monitor={ctx.monitor} onOpenIdea={ctx.openIdea} />
    {/* T-1645: the old Desk's Learn mode (desk-v2.js: one explanation line per case step), from the header's one Learn switch */}
    {ctx.learn && M.STEP_LEARN[c.id] && !st.na ? <p className={styles.learn} data-testid="learn-line">{M.STEP_LEARN[c.id]}</p> : null}
  </div>;
}
function groupsBody(cards, extra = null) {
  const parts = cards.filter(c => c.face.length || c.groups.length || c.tip);
  if (!parts.length && !extra) return null;
  return <div className={styles.facts} data-testid="card-more-facts">
    {parts.map(c => <section key={c.id}><h4>{c.title}</h4>
      {c.face.length ? <FactRows rows={rows(c.face)} label={c.title} /> : null}
      {c.groups.map(g => <FactRows key={g.title} rows={rows(g.rows)} label={`${c.title}: ${g.title}`} />)}
      {c.tip ? <p className={styles.state}>{c.tip}</p> : null}</section>)}
    {extra}
  </div>;
}

function eventsBody(items) {
  if (!items.length) return <EmptyState title="No alerts on this idea yet." reason="Alerts appear here when this idea meets an alert condition." today />;
  return <ol className={styles.events}>{items.map((i, k) => <li key={k}><span className={styles.tm}>{F.istClock(i.at)}</span><span className={styles.glyph} data-tier={i.tier} /><span>{text(i.text)}</span></li>)}</ol>;
}

function scoreBody(s) {
  const n = v => (typeof v === 'number' && Number.isFinite(v));
  return <section data-testid="score-card"><h4>{V.CARD_NAMES.score}</h4>
    <p className={styles.state}>Ranking points {n(s.total) ? s.total.toFixed(1) : '—'} of 100: an ordering aid, not a rating and not advice</p>
    {s.parts.map(p => <div key={p.id} className={styles.scorerow} data-part={p.id}><span>{text(p.label)}</span>
      <span className={styles.scorebar}><i style={{width: `${n(p.max) && p.max > 0 ? Math.max(0, Math.min(100, (p.points / p.max) * 100)) : 0}%`}} /></span>
      <span>{n(p.points) ? p.points.toFixed(1) : '—'} / {p.max}</span></div>)}
    <p className={styles.state}>{text(s.basis || 'UNCALIBRATED weights')}</p>
  </section>;
}

/** The Decision card's face: take or not with its one reason, when the idea lapses, the four answers (one line each). */
function decisionBody(row, plain, st, ctx) {
  const v = M.rowView(row, ctx.glossary, true);
  const verdict = v.take ? {tone: 'ok', text: `Ready - verified: ${v.take.why.replace(/^Why verified:\s*/, '') || 'every check passes'}`}
    : v.watch ? {tone: 'act', text: v.watch} : row.kind === 'waiting' ? {tone: 'info', text: 'Approved: waiting for your entry'} : null;
  const lapse = row.kind === 'waiting' ? F.leftText(row.src.lapse_at) : '';
  const listed = onListLine(row.idea || row.src?.idea, row.src);   // T-3216: a plain fact, never a reason to take it
  return <div className={styles.facts} data-testid="decision-card">
    {verdict ? <p className={styles.notice} data-tone={verdict.tone} data-testid="decision-verdict">{text(verdict.text)}</p> : null}
    {listed ? <p className={styles.state} data-testid="on-tonights-list">{text(listed)}</p> : null}
    {lapse ? <p className={styles.state} data-testid="decision-expiry">{text(lapse)}</p> : null}
    {plain && plain.answers.length ? <ul className={styles.plainlist} data-testid="plain-card">
      {plain.answers.map(a => <li key={a.id} className={styles.plainq} data-q={a.id} data-tone={a.tone} title={a.basis ? `${a.question} ${a.text} (${a.basis})` : `${a.question} ${a.text}`}>
        <i className={styles.dot} data-tone={a.tone} /><span className={styles.plainqq}>{a.question}</span><span className={styles.plaina}>{text(a.text)}</span>
      </li>)}</ul> : null}
  </div>;
}

/** The idea and the day's NIFTY plan in one line (lib/desk-logic/against-plan.js). */
export function planLine(row, ctx) {
  const opt = optionSubjectOf(row);
  const s = row.src || {};
  const side = ctx.head?.side?.side || s.side || s.payload?.side || null;
  const subject = {underlying: opt?.underlying || s.payload?.symbol || s.idea?.symbol || row.symbol || '', optionType: opt?.optionType || null, side};
  const nifty = M.indexQuoteOf(ctx.indices, 'NIFTY', ctx.now)?.value ?? null;
  return PLAN.againstPlan(subject, ctx.plan?.session_plan || null, nifty);
}

/** The case cards (GridCard[]) for one selected row. ctx: {T, steps, head, glossary, isAcked, actions, monitor, openIdea,
 *  aiCore, test, readOnly, learn, phone, budget, riskDay, plan, indices, now, staleAfterS}. */
/** T-2557: the cards an idea's case has (CARD_ORDER: Decision, Size, Trade levels, Against the plan, Past results, This
 *  idea's alerts, AI note), each with its title and the shared loading skeleton, while the Desk's first monitor read is
 *  pending (no row to select yet): the case area is never a blank box. */
export const PENDING_CASE_CARDS = Object.freeze(['decision', 'size', 'levels', 'plan', 'past', 'events', 'ai']);
export function pendingCaseCards() {
  return PENDING_CASE_CARDS.map(id => ({id, title: V.CARD_NAMES[id], body: <Loading label={`Loading ${V.CARD_NAMES[id]}`} lines={2} />}));
}

export function caseCards(row, ctx) {
  const {T, steps} = ctx;
  const out = [];
  const byId = new Map(steps.map(s => [s.id, s]));
  const cards = V.factCards(steps, T);
  const card = id => cards.find(c => c.id === id) || null;
  const ideaCase = IDEA_KINDS.has(row.kind);
  const plain = row.kind === 'idea' ? M.plainOf(row.src, ctx.glossary) : null;
  const sp = row.idea && row.idea.score_parts;
  const score = sp && Array.isArray(sp.parts) && sp.parts.length ? scoreBody(sp) : null;
  if (ideaCase) {
    // act now: the decision (the idea's own step facts and how it was ranked open in its drawer) and the money per lot
    const dec = byId.get('decision');
    out.push({key: 'decision', actionable: false, card: {id: 'decision', title: V.CARD_NAMES.decision, provenance: liveOrReplay(row, ctx),
      chip: dec?.chip?.text ? <Chip text={text(dec.chip.text)} tone={dec.chip.tone} data-field="step-chip" /> : null,
      body: decisionBody(row, plain, dec, ctx), full: groupsBody(['alert', 'idea', 'evidence', 'decision'].map(card).filter(Boolean), score)}});
    const risk = card('risk');
    out.push({key: 'size', card: {id: 'size', title: V.CARD_NAMES.size, provenance: liveOrReplay(row, ctx),
      body: <SizeCard row={row} budget={ctx.budget || null} room={roomToday(ctx.riskDay)} />, full: risk ? groupsBody([risk]) : null}});
  }
  const L = T ? V.levelsCardOf(T) : null;
  if (L) out.push({key: 'levels', card: {id: 'levels', title: V.CARD_NAMES.levels, provenance: liveOrReplay(row, ctx), body: levelsBody(L, row, ctx.test)}});
  if (row.hardToExit && Array.isArray(row.hardToExitFacts)) {
    out.push({key: 'exit-liquidity', card: {id: 'exit-liquidity', title: 'Exit liquidity', provenance: liveOrReplay(row, ctx), body: <FactRows rows={rows(row.hardToExitFacts)} label="Exit liquidity" testId="thin-exit-facts" />}});
  }
  if (ideaCase) {
    const p = planLine(row, ctx);
    out.push({key: 'plan', card: {id: 'plan', title: V.CARD_NAMES.plan,
      body: <p className={styles.notice} data-testid="against-plan" data-state={p.state}>{p.text}</p>}});
    const head = ctx.head?.past;
    // T-2642 Part 8: the idea type's lifecycle stage beside the backtest figure (server: type_lifecycle via the monitor)
    const stage = row.test || ctx.test ? null : stageLineOf({payload: row.src?.payload, idea: row.idea}, ctx.monitor?.queue?.proven_types?.stages);
    if (head) out.push({key: 'past', card: {id: 'past', title: V.CARD_NAMES.past, provenance: MODELLED,
      body: <><Chip text={head.text} tone={head.tone} title={head.tip} testid="past-results" data-stale={head.stale || undefined} />
        {stage ? <p className={styles.notice} data-testid="idea-type-stage" data-state={stage.state || 'unknown'}>{stage.text}</p> : null}</>}});
  }
  // information: where the option's strike sits in today's chain (one line; lib/option-context.js), this idea's alerts,
  // the AI note (one sentence on the face, the whole note in the drawer)
  if (!ctx.test && optionSubjectOf(row)) out.push({key: 'strike', card: {id: 'strike', title: V.CARD_NAMES.strike, provenance: liveOrReplay(row, ctx),
    body: <OptionWallsLine row={row} now={ctx.now} staleAfterS={ctx.staleAfterS ?? null} learn={ctx.learn} />}});
  out.push({key: 'events', card: {id: 'events', title: V.CARD_NAMES.events, body: eventsBody(M.caseEvents(row, ctx.isAcked))}});
  // T-1082: the owner's demo switch hides the AI note card (lib/ai-visibility.js)
  if (!ctx.aiHidden) out.push({key: 'ai', card: {id: 'ai', title: V.CARD_NAMES.ai, body: <AiNote core={ctx.aiCore} row={row} brief />, full: <AiNote core={ctx.aiCore} row={row} />}});
  // an ended idea's or a closed trade's own steps (Outcome, ...) stay cards of their own
  // (how it was ranked rides in the first one's drawer: drawer only, never a card face)
  if (!ideaCase) {
    cards.forEach((c, i) => {
      const st = byId.get(c.id);
      out.push({key: c.id, actionable: c.actionable, card: {id: c.id, title: c.title, provenance: row.kind === 'ended' && !row.test && !ctx.test ? provenanceLabel('PAPER', 'paper') : liveOrReplay(row, ctx), chip: st.chip?.text ? <Chip text={text(st.chip.text)} tone={st.chip.tone} data-field="step-chip" /> : null,
        body: stepBody(c, st, row, ctx), full: groupsBody([{...c, face: []}], i === 0 ? score : null)}});
    });
  }
  // T-1657: the user's process note on the selected idea (not on TEST rows: replay ideas are not the user's trades)
  if (row.ideaId && !row.test && !ctx.test) out.push({key: 'process', card: {id: 'process', title: row.kind === 'ended' ? 'One lesson' : PROCESS_TITLE, body: <ProcessNote key={row.ideaId} ideaId={row.ideaId} readOnly={ctx.readOnly} save={ctx.actions.saveProcess} lessonOnly={row.kind === 'ended'} closeKind={row.idea?.approval?.close_kind} />}});
  const rank = x => { const i = V.CARD_ORDER.indexOf(x.key); return x.actionable ? 0.5 : i < 0 ? V.CARD_ORDER.length : i; };
  const ordered = out.map((x, i) => ({...x, i})).sort((a, b) => rank(a) - rank(b) || a.i - b.i);
  return (ctx.phone ? ordered.filter(x => PHONE_CARDS.includes(x.key)) : ordered).map(x => x.card);
}
