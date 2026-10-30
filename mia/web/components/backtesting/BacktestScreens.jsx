'use client';
// T-1403 P6 (T-1394 section 6.7): Backtest on the one-layout template. Tabs (in the shell header): Idea families (the
// nightly results, one card per family and side), Paper (the paper ledger), Test a day (recorded-day runs) and Run a test
// (the daily engine, saved runs, the Test-a-day summary, My strategies:
// components/ResearchWorkspace). Containers only: hooks/useBacktest + hooks/usePaperLedger -> ./backtest-screens ->
// PageLayout. Replay / paper figures are labelled; nothing here approves, sizes or places a trade.
import {useEffect, useState} from 'react';
import {PageLayout, Chip} from '@/components/ui';
import {useBacktestFamilies} from '@/hooks/useBacktest';
import {usePaperLedger} from '@/hooks/usePaperLedger';
import {istStamp} from '@/lib/ist-format';
import PaperLedger from '@/components/paper-ledger/PaperLedger';
import OutsideCalls from '@/components/paper-ledger/OutsideCalls';
import {readLearn} from '@/components/shell/teaching';
import {closestView, familyCards, familyKpis, howToRead, paperKpi} from './backtest-screens';
import styles from './Backtest.module.css';
import own from './BacktestScreens.module.css';

// T-1056 (owner 18 Oct: "back testing has results but no evidence attached"): each family opens its newest example wins
// and stops, each with a link to the chart at the entry.
/** A contract may break after its symbol (BAJAJ-AUTO / 26OCT9000PE), never inside either part. */
function Traded({symbol, traded}) {
  const s = String(symbol || ''), t = String(traded || '');
  return s && t.startsWith(s) && t !== s ? <>{s}<wbr />{t.slice(s.length)}</> : t;
}
/** Entry · stop · T1 one per line ("premium" on its own line for an option), each figure whole. */
function Levels({text}) {
  const premium = String(text).endsWith(' (premium)');
  const values = String(text).replace(/ \(premium\)$/, '').split(' · ');
  return <>{values.map((v, i) => <span key={i} className={own.level}>{v}</span>)}{premium ? <span className={own.level}>premium</span> : null}</>;
}

export function Examples({rows}) {
  if (!rows.length) return <p className={styles.note}>No example trades stored yet: they appear after the next nightly backtest run.</p>;
  // live 23 Oct: in the drawer the one-line table ran past its right edge (Net and Chart cut off); its cells wrap at the
  // spaces between words and figures, so every column is in view and no figure is split
  return <div className={`${styles.tableWrap} ${own.examplesWrap}`}><table className={`${styles.table} ${own.examples}`} data-testid="backtest-examples">
    <thead><tr><th scope="col">Entry (IST)</th><th scope="col">Traded</th><th scope="col">Entry · stop · T1</th><th scope="col">Result</th><th scope="col">Net</th><th scope="col"><span className={styles.srOnly}>Chart</span></th></tr></thead>
    <tbody>{rows.map(t => <tr key={t.key} data-kind={t.kind}>
      {/* the contract names its symbol, so one Traded column (the symbol alone for a stock); the three levels stack */}
      <td>{t.entry}</td><th scope="row" title={t.symbol}><Traded symbol={t.symbol} traded={t.traded} /></th><td><Levels text={t.levels} /></td>
      <td className={styles[t.resultTone]}>{t.result}</td><td className={styles[t.netTone]}>{t.net}</td>
      <td><a className={styles.jump} href={t.chart}>Chart ↗</a></td>
    </tr>)}</tbody>
  </table></div>;
}

const TONE_WORD = {gain: 'MADE MONEY', loss: 'LOST MONEY', none: 'NOT TESTED'};

/** T-2341: Learn notes (the shell's Learn mode only): education about reading a backtest, never advice. */
function Learn({notes, on}) {
  return on && notes?.length ? <>{notes.map(n => <p key={n} className={styles.note} data-learn>{n}</p>)}</> : null;
}

function Lines({c}) {
  return <>{c.lines.map(l => <p key={l.id} className={own.line} data-line={l.id}>{l.text}</p>)}</>;
}

function familyCard(c, basis, learn) {
  const head = <>
    <p className={own.big} data-tone={c.tone}>{c.value} <span className={own.line}>{c.valueLabel}</span></p>
    <p className={own.line}>{c.word}</p>
    <Lines c={c} />
    <p className={own.line} data-testid="backtest-meaning"><strong>What this means:</strong> {c.meaning}</p>
  </>;
  return {
    id: c.id, title: c.title, chip: <Chip tone="info">{TONE_WORD[c.tone] || c.word}</Chip>,
    body: <div data-family={c.family} data-testid="backtest-family">
      {head}
      <p className={own.line}>Certification: {c.certWord} · {c.examplesLabel}</p>
      <Learn notes={c.learn} on={learn} />
    </div>,
    detail: <>
      {head}
      <Learn notes={c.learn} on={learn} />
      {c.regimes.length ? <><h3 className={own.sub}>Long run by market trend</h3>
        <ul className={own.list} data-testid="backtest-regimes">{c.regimes.map(g => <li key={g.key} className={own.line}>{g.text}</li>)}</ul></> : null}
      {c.lossFilter ? <><h3 className={own.sub}>Loss filters</h3><p className={own.line} data-testid="backtest-loss-filter">{c.lossFilter}</p></> : null}
      {c.realOption ? <><h3 className={own.sub}>Real option prices</h3><p className={own.line} data-testid="backtest-real-option">{c.realOption}</p></> : null}
      <Learn notes={c.learnDetail} on={learn} />
      <p className={own.line}>Sessions {c.sessions} · certification: {c.certWord}</p>
      <h3 className={own.sub}>Newest example wins and stops</h3>
      <Examples rows={c.examples} />
      {basis.map(b => <p key={b} className={styles.note}>{b}</p>)}
    </>,
  };
}

/** T-2432: the "closest to certified" card (one card, a vertical list; the order and figures come from the server). */
function closestCard(v) {
  const base = {id: 'closest', title: 'Closest to certified', chip: <Chip tone="info">PAPER-SIMULATED</Chip>};
  if (v.state === 'missing') return null;   // an answer from before T-2432 has no list: no card
  if (v.state === 'na') return {...base, state: 'na', reason: v.reason};
  if (v.state === 'empty') return {...base, body: <p className={own.line} data-testid="closest-empty">Nothing is waiting on certification.</p>};
  return {...base, body: <>
    {v.old ? <p className={own.line} data-testid="closest-old">{v.old}</p> : null}
    <ol className={own.list} data-testid="closest-list">
      {v.rows.map(r => <li key={r.key} data-testid="closest-row">
        <p className={own.sub}>{r.rank}. {r.title} <span className={own.line}>· on {r.evidence}</span></p>
        <p className={own.line}>{r.stage} · {r.misses}</p>
        {r.checks.map(c => <p key={c.id} className={own.line} data-testid="closest-check">{c.label}: {c.text}</p>)}
      </li>)}
    </ol>
    {v.more ? <p className={own.line}>And {v.more} more further away.</p> : null}
    <p className={own.line}>{v.bar}</p>
    {v.basis ? <p className={own.line}>{v.basis}</p> : null}
  </>};
}

/** Backtest › Idea families: has each kind of idea made money before, after costs. */
export function BacktestFamilies() {
  const families = useBacktestFamilies();
  const paper = usePaperLedger('LIVE');
  const kpis = familyKpis({families: families.isError ? null : families.data, paper: paper.isError ? null : paper.data,
    errors: {families: families.isError, paper: paper.isError}});
  const {cards: fams, view} = familyCards(families.data, istStamp);
  const older = view?.older !== null && view?.older !== undefined;
  const how = howToRead(families.data, view);
  const [learn, setLearn] = useState(false);   // the shell's Learn mode (header ? menu), read once on mount
  useEffect(() => setLearn(readLearn()), []);
  const cards = !view ? (families.isError ? [{id: 'families', title: 'Nightly backtest results', state: 'na', reason: families.error?.message || 'Backtest results unavailable'}] : [])
    : view.unavailable ? [{id: 'families', title: 'Nightly backtest results', state: 'na', reason: view.unavailable}]
      : [
        // T-2341: one card per family (no summary card repeating their figures; the T-1535 comparison chart is retired)
        ...(view.empty ? [{id: 'families', title: 'Nightly backtest results', body: <p className="ui-state">The latest run has no family results.</p>}] : fams.map(c => familyCard(c, how.basis, learn))),
        ...[closestCard(closestView(families.data))].filter(Boolean),
        {id: 'how', title: 'How to read this', chip: <Chip tone="info">REPLAY</Chip>, body: <>
          {how.lines.map(l => <p key={l} className={own.line} data-testid="backtest-how-line">{l}</p>)}
          {view.runStamp ? <p className={own.line} title={view.runStamp.title}>{view.runStamp.text}.</p> : null}
          {how.recentNote ? <p className={own.line} data-testid="backtest-recent-note">{how.recentNote}</p> : null}
          <Learn notes={how.learn} on={learn} />
        </>,
          full: how.basis.length ? <>{how.basis.map(b => <p key={b} className={own.line}>{b}</p>)}</> : null},
        ...(older ? [{id: 'version', title: 'Rules version', state: 'stale', chip: <Chip tone="act">OLDER VERSION</Chip>,
          body: <p className={own.line} data-testid="backtest-older">{view.status.kind === 'rules' ? `${view.status.text}.` : view.older || 'These results were built for an older version of the rules.'}</p>}] : []),
        ...(view.partial ? [{id: 'data-dates', title: 'Data dates', state: 'stale', chip: <Chip tone="act">PARTIAL DATA</Chip>,
          body: <p className={own.line} data-testid="backtest-partial">{view.status.kind === 'partial' || view.status.kind === 'current' ? `${view.status.text}.` : `Data in these results: ${view.partial}.`}</p>}] : []),
      ];
  return <main className={own.screen} data-page="backtest-families" data-testid="backtest-families">
    <h1 className="ui-sr">Backtest · Idea families</h1>
    <PageLayout label="Backtest · Idea families" kpis={kpis} cards={families.status === 'pending' ? [] : cards} />
  </main>;
}

/** Backtest › Paper: the server-scored paper ledger (LIVE and REPLAY kept apart), session rows on demand. */
export function BacktestPaper() {
  const live = usePaperLedger('LIVE');
  const replay = usePaperLedger('REPLAY');
  const body = d => (live.isError && !d ? null : d);
  const cells = Array.isArray(live.data?.cells) ? live.data.cells : [];
  const replayCells = Array.isArray(replay.data?.cells) ? replay.data.cells : [];
  const built = Array.isArray(live.data?.runs) ? live.data.runs.at(-1)?.built_at : null;
  const help = 'Server-scored paper rows; replay stays separate from LIVE.';
  const pending = (id, label, source) => ({id, label, value: null, loading: !live.isError, reason: live.isError ? 'the paper ledger did not answer' : undefined, help, source});
  const ok = live.data && live.data.status !== 'UNAVAILABLE';
  const kpis = [
    paperKpi(body(live.data), {paper: live.isError}),
    ok ? {id: 'rows', label: 'Live paper rows', value: String(live.data.live_rows ?? 0), change: `minimum ${live.data.min_n ?? '—'}`, state: 'info', asOf: built, staleAfterS: 36 * 3600, help, source: 'paper-ledger live_rows, min_n'} : pending('rows', 'Live paper rows', 'paper-ledger live_rows'),
    ok ? {id: 'cells', label: 'Scored cells', value: String(cells.length), change: 'family · rule · gate', state: 'info', asOf: built, staleAfterS: 36 * 3600, help, source: 'paper-ledger cells.length'} : pending('cells', 'Scored cells', 'paper-ledger cells'),
    ok ? {id: 'built', label: 'Scores built', value: built ? istStamp(built)?.split(', ').at(-1)?.replace(' IST', '') || 'Unknown' : 'Not built', state: live.data.freshness?.stale ? 'act' : 'ok',
      change: live.data.freshness?.stale ? 'last scores kept' : 'current', asOf: built, staleAfterS: 36 * 3600, help: 'When the server last scored the paper rows', source: 'paper-ledger runs[-1].built_at, freshness.stale'} : pending('built', 'Scores built', 'paper-ledger runs'),
    replay.data ? {id: 'replay', label: 'Replay studies', value: replay.data.status === 'UNAVAILABLE' ? null : String(replayCells.length), reason: replay.data.status === 'UNAVAILABLE' ? replay.data.reason || 'no replay scores' : undefined,
      change: 'REPLAY / SIMULATED', state: 'info', help: 'Replay-scored cells, kept apart from live paper', source: 'paper-ledger?kind=REPLAY cells.length'}
      : {id: 'replay', label: 'Replay studies', value: null, loading: !replay.isError, reason: replay.isError ? 'the replay scores did not answer' : undefined, help, source: 'paper-ledger?kind=REPLAY'},
  ];
  return <main className={own.screen} data-page="backtest-paper">
    <h1 className="ui-sr">Backtest · Paper</h1>
    <PageLayout label="Backtest · Paper" kpis={kpis}>
      <div className={own.body} role="region" aria-label="Paper ledger" data-testid="paper-ledger-body">
        {/* T-1594: the last session's cards one by one, with what happened and your marks (kept until the next 09:00) */}
        <p className={own.line}><a href="/paper-ledger?view=day-review" data-testid="day-review-link">Day review: each card of the last session, mark which worked ▸</a></p>
        <PaperLedger />
        {/* T-2218: pasted third-party calls on paper, never mixed with MarketMind's rows above */}
        <OutsideCalls />
      </div>
    </PageLayout>
  </main>;
}
