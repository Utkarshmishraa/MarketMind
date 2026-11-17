'use client';
// T-3650 (owner 15 Nov 2026): the AI page's training-round cards. One card per round (newest first): its data, settings,
// time and test set as glance rows, then per setup a bar per reader (tuned model, base model, numeric reader, "fails"
// every time) with its range whisker, and the invented-figures count. One trend card: each round's tuned accuracy
// against the numeric reader and "fails" every time. Numbers and verdict words are the server's (./ai-rounds.ts formats).
import type {GridCard} from '@/components/ui';
import GlanceRows from '@/components/ui/GlanceRows';
import type {LiveReader, LiveView, ReaderBar, ReviewSetup, ReviewView, RoundCard, RoundsView, TrendPoint} from './ai-rounds';
import styles from './AiRounds.module.css';

function Bar({b}: {b: ReaderBar}) {
  return <div className={styles.row} data-testid="ai-round-bar" data-reader={b.reader}>
    <span className={styles.name}>{b.words}</span>
    <span className={styles.track} aria-hidden="true">
      {b.barPct !== null ? <span className={b.tuned ? styles.fillTuned : styles.fill} style={{width: `${b.barPct}%`}} /> : null}
      {b.lowPct !== null && b.highPct !== null
        ? <span className={styles.range} style={{left: `${b.lowPct}%`, width: `${Math.max(0, b.highPct - b.lowPct)}%`}} /> : null}
    </span>
    <span className={styles.value}>{b.value}{b.brier ? `, Brier ${b.brier}` : ''}</span>
  </div>;
}

/** One reader's line: accuracy, balanced accuracy, recalls, Brier against the prevalence Brier, skill, the matrix. */
const readerLine = (r: LiveReader) => (r.n ? `${r.reader}: ${r.accuracy} right of ${r.n}, balanced ${r.balanced}, hold recall ${r.holdRecall}, `
  + `fail recall ${r.failRecall}, Brier ${r.brier} (prevalence ${r.prevalenceBrier}, skill ${r.skill}); ${r.confusion}` : `${r.reader}: no resolved alert yet`);

function ReviewSet({s}: {s: ReviewSetup}) {
  return <div data-testid="ai-review-setup" data-setup={s.setup}>
    <p className={styles.label}>{s.words}: {s.classes}</p>
    {s.readers.map((r) => <p key={r.reader} className={styles.note} data-reader={r.reader}>{readerLine(r)}</p>)}
  </div>;
}

/** T-3655: the outside-review figures, inside the round's own card (never a card of their own). */
function Review({v, id}: {v: ReviewView; id: string}) {
  return <section className={styles.setup} data-testid="ai-round-review">
    <h3 className={styles.head}>Review figures: class mix, hits and misses, Brier skill</h3>
    {v.setups.map((s) => <ReviewSet key={s.setup} s={s} />)}
    {v.facts.length ? <GlanceRows scope={`ai-review-${id}`} rows={v.facts.map((x) => ({key: x.label, label: x.label, value: x.value, sentence: x.value}))} /> : null}
    {v.locked.map((l) => <div key={l.name} data-testid="ai-review-locked">
      <h3 className={styles.head}>{`Locked read: ${l.name}`}</h3>
      {l.words ? <p className={styles.note}>{l.words}</p> : null}
      {l.setups.map((s) => <ReviewSet key={s.setup} s={s} />)}
    </div>)}
  </section>;
}

function RoundBody({r}: {r: RoundCard}) {
  return <div data-testid="ai-round" data-round={r.id}>
    <p className={styles.label}>{r.label}</p>
    {r.verdict ? <p className={styles.verdict} data-beats={r.beats === null ? 'unknown' : String(r.beats)}>{r.verdict}</p> : null}
    <GlanceRows scope={`ai-round-${r.id}`} rows={r.rows.map((x, i) => ({key: `${x.label}-${i}`, label: x.label, value: x.value, sentence: x.value}))} />
    {r.setups.map((s) => <section key={s.setup} className={styles.setup} data-testid="ai-round-setup" data-setup={s.setup}>
      <h3 className={styles.head}>{s.words}{s.n !== null ? ` (${s.n} items)` : ''}</h3>
      {s.bars.map((b) => <Bar key={b.reader} b={b} />)}
    </section>)}
    {r.review ? <Review v={r.review} id={r.id} /> : null}
  </div>;
}

function Trend({points}: {points: TrendPoint[]}) {
  if (!points.length) return <p className="ui-state">No round scored yet.</p>;
  return <div data-testid="ai-round-trend">
    {points.map((p) => <section key={p.id} className={styles.setup} data-testid="ai-trend-point" data-round={p.id}>
      <h3 className={styles.head}>{p.title}</h3>
      {([['Tuned model', p.tuned, p.tunedPct, true], ['Numeric reader', p.numeric, p.numericPct, false],
        ["Says 'fails' every time", p.fails, p.failsPct, false]] as const).map(([name, value, w, tuned]) =>
        <div key={name} className={styles.row}>
          <span className={styles.name}>{name}</span>
          <span className={styles.track} aria-hidden="true">{w !== null ? <span className={tuned ? styles.fillTuned : styles.fill} style={{width: `${w}%`}} /> : null}</span>
          <span className={styles.value}>{value} right</span>
        </div>)}
      {p.words ? <p className={styles.note}>{p.words}</p> : null}
    </section>)}
  </div>;
}

/** T-3656: the research predictor's rolling live figures, a card of its own beside (never inside) the round results. */
function LiveBody({v}: {v: LiveView}) {
  return <div data-testid="ai-live-research">
    <p className={styles.verdict} data-testid="ai-live-label">{v.label}</p>
    <p className={styles.note}>{`${v.model}: ${v.mode}. Last evaluated ${v.evaluatedAt}.`}</p>
    <GlanceRows scope="ai-live-counts" rows={v.counts.map((c) => ({key: c.label, label: c.label, value: c.value, sentence: `${c.label}: ${c.value}`}))} />
    {v.definitions.map((d) => <section key={d.definition} className={styles.setup} data-testid="ai-live-definition" data-definition={d.definition}>
      <h3 className={styles.head}>{d.words}{d.own ? ' (what the predictor was trained on)' : ''}{d.provisional ? ', PROVISIONAL: costs not yet verified' : ''}</h3>
      {d.groups.map((g) => <div key={g.group} data-testid="ai-live-group" data-group={g.group}>
        <p className={styles.label}>{g.words}</p>
        {g.readers.map((r) => <p key={r.reader} className={styles.note} data-reader={r.reader}>{readerLine(r)}</p>)}
      </div>)}
    </section>)}
  </div>;
}

function liveCards(view: RoundsView): GridCard[] {
  return view.live ? [{id: 'live-research', title: 'Research predictor on live alerts (rolling)', urgency: 'info', body: <LiveBody v={view.live} />}] : [];
}

/** The round cards for the page grid: info level (nothing here asks for an action). */
export function aiRoundCards(view: RoundsView): GridCard[] {
  if (view.state !== 'ok') {
    // T-3814 (live 17 Nov: "Nothing yet: Training rounds"): gathered into the grid's "Nothing yet" line, the title says why
    return [{id: 'rounds', title: view.state === 'empty' ? 'Training rounds (none scored yet)' : 'Training rounds', urgency: 'info', state: view.state === 'na' ? 'na' : undefined,
      reason: view.state === 'na' ? view.reason || undefined : undefined, empty: view.state === 'empty',   // UI refinement A6 / X20
      body: view.state === 'empty' ? <p className="ui-state" data-testid="ai-rounds-empty">{`No rounds yet: ${view.reason}.`}</p> : null},
    ...liveCards(view)];
  }
  return [
    {id: 'rounds-trend', title: 'Training rounds: trend', urgency: 'info', body: <Trend points={view.trend} />},
    ...view.rounds.map((r): GridCard => ({id: `round-${r.id}`, title: r.title, urgency: 'info', body: <RoundBody r={r} />})),
    ...liveCards(view),
  ];
}
