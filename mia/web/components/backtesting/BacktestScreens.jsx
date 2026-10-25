'use client';
// T-1403 P6 (T-1394 section 6.7): Backtest on the one-layout template. Tabs (in the shell header): Idea families (the
// nightly results, one card per family and side), Paper (the paper ledger), Test a day (placeholder: the one-day test of
// T-1390 is not wired to the page yet) and Run a test (the daily engine, saved runs, the Test-a-day summary, My strategies:
// components/ResearchWorkspace). Containers only: hooks/useBacktest + hooks/usePaperLedger -> ./backtest-screens ->
// PageLayout. Replay / paper figures are labelled; nothing here approves, sizes or places a trade.
import {PageLayout, Chip} from '@/components/ui';
import {useBacktestFamilies} from '@/hooks/useBacktest';
import {usePaperLedger} from '@/hooks/usePaperLedger';
import {istStamp} from '@/lib/ist-format';
import PaperLedger from '@/components/paper-ledger/PaperLedger';
import {familyResultChart, familyCards, familyKpis, paperKpi} from './backtest-screens';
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

/** T-1535: the average trade after costs of every idea family on one axis: zero line, loss left / profit right, the
 * likely range as a whisker, trades and Target 1 hit rate in words. Worst first; the headline names the best one. */
export function FamilyResultChart({chart}) {
  if (!chart.rows.length) return <p className="ui-state">No family has a tested result yet.</p>;
  return <figure className={own.exp} data-viz="expectancy" data-testid="backtest-expectancy">
    <figcaption className={own.expHead}>{chart.headline}</figcaption>
    <ol className={own.expRows}>
      {chart.rows.map(r => <li key={r.key} className={own.expRow} data-family={r.key} data-sign={r.sign} data-best={r.key === chart.best || undefined}
        title={`${r.name}: ${r.value} per trade after costs · ${r.line}`}>
        <span className={own.expName}>{r.name}</span><span className={own.expValue} data-sign={r.sign}>{r.value}</span>
        <span className={own.expTrack} role="img" aria-label={`${r.name}: ${r.value} per trade after costs`}>
          {chart.ticks.map(t => <b key={t.v} className={own.expTick} data-zero={t.v === 0 || undefined} style={{left: `${t.x}%`}} />)}
          <i className={own.expBar} data-sign={r.sign} style={{left: `${r.bar.left}%`, width: `${r.bar.width}%`}} />
          {r.band ? <i className={own.expBand} data-band style={{left: `${r.band.left}%`, width: `${r.band.width}%`}} /> : null}
        </span>
        <span className={own.expLine}>{r.line}</span>
      </li>)}
    </ol>
    <div className={own.expAxis} aria-hidden="true">{chart.ticks.map(t => <span key={t.v} style={{left: `${t.x}%`}}>{t.label}</span>)}</div>
    <p className={own.line}>Per trade after costs, on past sessions. Left of ₹0 lost money, right of it made money; the whisker is the likely range.{chart.untested ? ` ${chart.untested} not tested yet.` : ''}</p>
  </figure>;
}

function familyCard(c, basis) {
  return {
    id: c.id, title: c.title, chip: <Chip tone="info">{TONE_WORD[c.tone] || c.word}</Chip>,
    body: <div data-family={c.family} data-testid="backtest-family">
      <p className={own.big} data-tone={c.tone}>{c.value}</p>
      <p className={own.line}>{c.word} · {c.line}</p>
      {/* T-1535: the chart takes the free cells a family card used to grow into, so its sessions and examples sit in the body */}
      <p className={own.line}>Sessions {c.sessions} · certification: {c.certWord} · {c.examplesLabel}</p>
    </div>,
    detail: <>
      <p className={own.big} data-tone={c.tone}>{c.value} <span className={own.line}>per trade after costs</span></p>
      <p className={own.line}>{c.word} · {c.line} · sessions {c.sessions} · certification: {c.certWord}</p>
      <h3 className={own.sub}>Newest example wins and stops</h3>
      <Examples rows={c.examples} />
      {basis ? <p className={styles.note}>{basis}</p> : null}
    </>,
  };
}

/** Backtest › Idea families: has each kind of idea made money before, after costs. */
export function BacktestFamilies() {
  const families = useBacktestFamilies();
  const paper = usePaperLedger('LIVE');
  const kpis = familyKpis({families: families.isError ? null : families.data, paper: paper.isError ? null : paper.data,
    errors: {families: families.isError, paper: paper.isError}});
  const {cards: fams, view} = familyCards(families.data, istStamp);
  const older = view?.older !== null && view?.older !== undefined;
  const chart = familyResultChart(families.data);
  const cards = !view ? (families.isError ? [{id: 'families', title: 'Nightly backtest results', state: 'na', reason: families.error?.message || 'Backtest results unavailable'}] : [])
    : view.unavailable ? [{id: 'families', title: 'Nightly backtest results', state: 'na', reason: view.unavailable}]
      : [
        // T-1535: the comparison first (which family is closest to profitable), then one card per family with its examples
        ...(view.empty ? [] : [{id: 'expectancy', title: 'Average trade after costs, by idea family', h: 2, asOf: families.data?.run?.finished_at, staleAfterS: 36 * 3600,
          body: <FamilyResultChart chart={chart} />, detail: <><FamilyResultChart chart={chart} />{view.basis ? <p className={styles.note}>{view.basis}</p> : null}</>}]),
        ...(view.empty ? [{id: 'families', title: 'Nightly backtest results', body: <p className="ui-state">The latest run has no family results.</p>}] : fams.map(c => familyCard(c, view.basis))),
        {id: 'how', title: 'How to read this', chip: <Chip tone="info">REPLAY</Chip>, body: <p className={own.line}>
          Per trade after costs, on past sessions. Not a forecast. {view.runStamp ? <span title={view.runStamp.title}>{view.runStamp.text}.</span> : null}</p>,
          full: view.basis ? <p className={own.line}>{view.basis}</p> : null},
        ...(older ? [{id: 'version', title: 'Rules version', state: 'stale', chip: <Chip tone="act">OLDER VERSION</Chip>,
          body: <p className={own.line} data-testid="backtest-older">{view.older || 'These results were built for an older version of the rules.'}</p>}] : []),
        ...(view.partial ? [{id: 'data-dates', title: 'Data dates', state: 'stale', chip: <Chip tone="act">PARTIAL DATA</Chip>,
          body: <p className={own.line} data-testid="backtest-partial">Data in these results: {view.partial}.</p>}] : []),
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
      <div className={own.body} role="region" aria-label="Paper ledger" tabIndex={0}>
        {/* T-1594: the last session's cards one by one, with what happened and your marks (kept until the next 09:00) */}
        <p className={own.line}><a href="/paper-ledger?view=day-review" data-testid="day-review-link">Day review: each card of the last session, mark which worked ▸</a></p>
        <PaperLedger />
      </div>
    </PageLayout>
  </main>;
}

/** Backtest › Test a day: placeholder (the one-day test of T-1390 runs from the command line; the page is not wired). */
export function BacktestTestDay() {
  const cards = [
    {id: 'testday', title: 'Test a day', w: 2, chip: <Chip tone="info">NOT WIRED YET</Chip>, body: <>
      <p className={own.line}>Runs the real idea lanes, inbox and store over one recorded day on a sandbox copy, with the clock set to the
        day (SIMULATED labels, outside 08:15–15:45 only). This page is not connected to it yet: nothing runs from here.</p>
    </>},
    {id: 'replay', title: 'Run a day', body: <p className={own.line}>A recorded day runs through the live idea lanes on <a href="/orchestrator">Desk › Review › Test a day</a> (one runner, SIMULATED).</p>},
  ];
  return <main className={own.screen} data-page="backtest-test-day">
    <h1 className="ui-sr">Backtest · Test a day</h1>
    <PageLayout label="Backtest · Test a day" cards={cards} />
  </main>;
}
