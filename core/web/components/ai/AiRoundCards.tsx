'use client';
// T-3650 (owner 15 Nov 2026): the AI page's training-round cards. One card per round (newest first): its data, settings,
// time and test set as glance rows, then per setup a bar per reader (tuned model, base model, numeric reader, "fails"
// every time) with its range whisker, and the invented-figures count. One trend card: each round's tuned accuracy
// against the numeric reader and "fails" every time. Numbers and verdict words are the server's (./ai-rounds.ts formats).
import type {GridCard} from '@/components/ui';
import GlanceRows from '@/components/ui/GlanceRows';
import type {ReaderBar, RoundCard, RoundsView, TrendPoint} from './ai-rounds';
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

function RoundBody({r}: {r: RoundCard}) {
  return <div data-testid="ai-round" data-round={r.id}>
    <p className={styles.label}>{r.label}</p>
    {r.verdict ? <p className={styles.verdict} data-beats={r.beats === null ? 'unknown' : String(r.beats)}>{r.verdict}</p> : null}
    <GlanceRows scope={`ai-round-${r.id}`} rows={r.rows.map((x, i) => ({key: `${x.label}-${i}`, label: x.label, value: x.value, sentence: x.value}))} />
    {r.setups.map((s) => <section key={s.setup} className={styles.setup} data-testid="ai-round-setup" data-setup={s.setup}>
      <h3 className={styles.head}>{s.words}{s.n !== null ? ` (${s.n} items)` : ''}</h3>
      {s.bars.map((b) => <Bar key={b.reader} b={b} />)}
    </section>)}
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

/** The round cards for the page grid: info level (nothing here asks for an action). */
export function aiRoundCards(view: RoundsView): GridCard[] {
  if (view.state !== 'ok') {
    return [{id: 'rounds', title: 'Training rounds', urgency: 'info', state: view.state === 'na' ? 'na' : undefined,
      reason: view.state === 'na' ? view.reason || undefined : undefined,
      body: view.state === 'empty' ? <p className="ui-state" data-testid="ai-rounds-empty">{`No rounds yet: ${view.reason}.`}</p> : null}];
  }
  return [
    {id: 'rounds-trend', title: 'Training rounds: trend', urgency: 'info', body: <Trend points={view.trend} />},
    ...view.rounds.map((r): GridCard => ({id: `round-${r.id}`, title: r.title, urgency: 'info', body: <RoundBody r={r} />})),
  ];
}
