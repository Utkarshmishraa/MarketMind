'use client';
// T-1403 P6 / T-2491 (owner 30 Oct 2026 night: "look at the screen and understand what has to be done ... club them, show
// similar details in the same places ... too complex"): Backtest › Idea families on the one-layout template.
//   KPI strip   the 3-second answer in numbers (./backtest-screens familyKpis): make money, lose money, certified (and
//               the nearest one's shortfall), trades tested, results through (current / not current / rules changed).
//   bar         one line under the KPIs: REPLAY, the exit the figures judge, the run time; "How to read this" (drawer).
//   cards       Needs a look (only when something is wrong: not current, older rules, partial, recent rows missing) ·
//               Idea families, ranked: ONE row per family and side (net per trade after costs signed and coloured, the
//               range over the last 20 / 60 sessions and the long run, last 20, trades, certification) · Closest to
//               certified as a checklist (have / need) · Long run by market trend (family x trend).
//   drawer      a row opens the family's full card: last 20 / 60 sessions, long run, the newest run, trend split, loss
//               filters, real option prices, certification, example trades with chart links, basis. ?family=<FAMILY-SIDE>
//               opens it on load.
// The paper figures and the outside calls are Backtest › Paper's (never repeated here); the backtest line on Desk cards is
// the Desk's. Container only: hooks/useBacktest -> ./backtest-screens + ./families-board -> PageLayout. Replay figures
// are labelled; nothing here approves, sizes or places a trade.
import {useEffect, useRef, useState} from 'react';
import {PageLayout, Chip, useDrawer} from '@/components/ui';
import {useBacktestFamilies} from '@/hooks/useBacktest';
import {istStamp} from '@/lib/ist-format';
import {readLearn} from '@/components/shell/teaching';
import {familyCards, familyKpis, howToRead} from './backtest-screens';
import {attention, barPos, certChecklist, familyRows, rangeScale, statusLine, trendMatrix} from './families-board';
import own from './BacktestScreens.module.css';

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

// T-1056 (owner 18 Oct: "back testing has results but no evidence attached"): each family's newest example wins and
// stops, each with a link to the chart at the entry.
export function Examples({rows}) {
  if (!rows.length) return <p className={own.line}>No example trades stored yet: they appear after the next nightly backtest run.</p>;
  return <div className={own.examplesWrap}><table className={own.examples} data-testid="backtest-examples">
    <thead><tr><th scope="col">Entry (IST)</th><th scope="col">Traded</th><th scope="col">Entry · stop · T1</th><th scope="col">Result</th><th scope="col">Net</th><th scope="col"><span className={own.sr}>Chart</span></th></tr></thead>
    <tbody>{rows.map(t => <tr key={t.key} data-kind={t.kind}>
      <td>{t.entry}</td><th scope="row" title={t.symbol}><Traded symbol={t.symbol} traded={t.traded} /></th><td><Levels text={t.levels} /></td>
      <td>{t.result}</td><td className={own.fig} data-tone={t.netTone}>{t.net}</td>
      <td><a className={own.jump} href={t.chart}>Chart ↗</a></td>
    </tr>)}</tbody>
  </table></div>;
}

/** T-2341: Learn notes (the shell's Learn mode only): education about reading a backtest, never advice. */
function Learn({notes, on}) {
  return on && notes?.length ? <>{notes.map(n => <p key={n} className={own.line} data-learn>{n}</p>)}</> : null;
}

/** A signed, coloured figure with its word for screen readers (never colour alone: the sign says it too). */
export function Fig({text, tone, big = false, title}) {
  return <span className={`${own.fig}${big ? ` ${own.big}` : ''}`} data-tone={tone} title={title}>{text}</span>;
}

/** The range of one family's figures on the shared scale: band low..high, a dot per window, zero in the middle. */
export function RangeBar({row, max}) {
  if (!row.points.length || !max) return <span className={own.track} aria-hidden="true" />;
  const lo = barPos(row.low, max), hi = barPos(row.high, max);
  const label = row.points.map(p => `${p.label} ${p.v > 0 ? '+' : p.v < 0 ? '−' : ''}₹${Math.abs(Math.round(p.v)).toLocaleString('en-IN')}`).join(' · ');
  return <span className={own.track} role="img" aria-label={`Range: ${label}`} title={label} data-testid="family-range">
    <span className={own.band} data-tone={row.high < 0 ? 'loss' : row.low > 0 ? 'gain' : 'none'} style={{left: `${lo}%`, width: `${Math.max(hi - lo, 1)}%`}} />
    {row.points.map(p => <span key={p.id} className={own.dot} data-point={p.id} style={{left: `${barPos(p.v, max)}%`}} />)}
  </span>;
}

/** A family's full card in the drawer (the model is ./backtest-screens familyCards). */
function FamilyDetail({c, row, basis, learn}) {
  return <div data-family={c.family} data-testid="backtest-family-detail">
    <p className={own.line}><Fig big text={c.value} tone={c.tone} /> <span>{c.valueLabel}</span></p>
    <p className={own.line} data-testid="backtest-meaning">{c.meaning}</p>
    <Learn notes={c.learn} on={learn} />
    <ul className={own.list}>{c.lines.map(l => <li key={l.id} className={own.line} data-line={l.id}>{l.text}</li>)}</ul>
    <p className={own.line}>Certification: <span className="ui-chip" data-tone={row.cert.tone}>{row.cert.word}</span> · sessions {c.sessions}</p>
    {c.regimes.length ? <><h3 className={own.sub}>Long run by market trend</h3>
      <ul className={own.list} data-testid="backtest-regimes">{c.regimes.map(g => <li key={g.key} className={own.line}>{g.text}</li>)}</ul></> : null}
    {c.lossFilter ? <><h3 className={own.sub}>Loss filters</h3><p className={own.line} data-testid="backtest-loss-filter">{c.lossFilter}</p></> : null}
    {c.realOption ? <><h3 className={own.sub}>Real option prices</h3><p className={own.line} data-testid="backtest-real-option">{c.realOption}</p></> : null}
    <Learn notes={c.learnDetail} on={learn} />
    <h3 className={own.sub}>Newest example wins and stops <span className={own.dim}>{c.examplesLabel}</span></h3>
    <Examples rows={c.examples} />
    {basis.map(b => <p key={b} className={own.line}>{b}</p>)}
  </div>;
}

/** Opens one family's full card in the drawer (a row click, or ?family= on load). */
const openFamily = (drawer, r, c, basis, learn) => c && drawer.open({id: `family:${r.key}`, title: r.title, size: 'wide',
  state: <Chip tone="info">REPLAY</Chip>, body: <FamilyDetail c={c} row={r} basis={basis} learn={learn} />});

/** The ranked family rows; a row opens the family's full card in the drawer. */
export function FamilyRows({rows, cards, basis, learn}) {
  const drawer = useDrawer();
  const max = rangeScale(rows);
  const byId = Object.fromEntries(cards.map(c => [c.id, c]));
  return <ul className={own.rows} data-testid="backtest-family-rows">
    <li className={own.head} aria-hidden="true"><span>Family · side</span><span>Per trade</span><span>Last 20 · 60 · long run</span><span>Last 20</span><span>Trades</span><span>Certification</span></li>
    {rows.map(r => {
      const c = byId[r.id];
      return <li key={r.key}>
        <button type="button" className={own.row} data-testid="backtest-family-row" data-family-key={r.key} data-tone={r.tone}
          title={`${r.title}: ${r.word}, ${r.netText} per trade after costs (long run) · open the full card`}
          onClick={() => openFamily(drawer, r, c, basis, learn)}>
          <span className={own.name}>{r.title}</span>
          <Fig text={r.netText} tone={r.tone} title={`${r.word} per trade after costs, long run`} />
          <RangeBar row={r} max={max} />
          <span className={own.num}>{r.recent ? <><span className={own.sr}>Last 20 sessions </span><Fig text={r.recent.text} tone={r.recent.tone} />{r.recent.few ? <span title="below the certification minimum: may be luck">*</span> : null}</> : '—'}</span>
          <span className={own.num}>{r.tradesText}<span className={own.sr}> trades</span></span>
          <span className="ui-chip" data-tone={r.cert.tone} data-testid="family-cert">{r.cert.word}</span>
        </button>
      </li>;
    })}
  </ul>;
}

/** Closest to certified as a checklist: each cell, then each failing check with have / need. */
function Checklist({v}) {
  return <>
    {v.old ? <p className={own.line} data-testid="closest-old">{v.old}</p> : null}
    <ol className={own.list} data-testid="closest-list">{v.rows.map(r => <li key={r.key} data-testid="closest-row">
      <p className={own.line}><b>{r.rank}. {r.title}</b> <span className="ui-chip" data-tone="act">{r.failing} short</span> <span className={own.dim}>{r.evidence}</span></p>
      <table className={own.table}><thead><tr><th scope="col">Check</th><th scope="col">Has</th><th scope="col">Needs</th></tr></thead>
        <tbody>{r.checks.map(k => <tr key={k.id} data-testid="closest-check"><td className={own.miss}>{k.label}</td><td>{k.have}</td><td>{k.need}</td></tr>)}</tbody></table>
    </li>)}</ol>
  </>;
}

/** The slim bar under the KPIs: REPLAY, the exit judged and the run time; "How to read this" opens the help drawer.
 *  ?family=<FAMILY-SIDE> opens that family's card once the rows are there. */
function StatusBar({line, help, openKey, rows, cards, basis, learn}) {
  const drawer = useDrawer();
  const opened = useRef(false);
  useEffect(() => {
    if (opened.current || !openKey) return;
    const r = rows.find(x => x.key === openKey);
    const c = r && cards.find(x => x.id === r.id);
    if (c) { opened.current = true; openFamily(drawer, r, c, basis, learn); }
  }, [openKey, rows, cards, basis, learn, drawer]);
  return <div className={own.bar} data-testid="backtest-status">
    <Chip tone="info">REPLAY</Chip>
    <span data-testid="summary-exit">{line.exit}</span>
    <span title="When the nightly run finished">· {line.run}</span>
    <span className={own.barEnd}>
      <button type="button" className="ui-btn" data-testid="backtest-help" onClick={() => drawer.open({id: 'backtest-help', title: 'How to read this', state: <Chip tone="info">REPLAY</Chip>, body: help})}>How to read this</button>
    </span>
  </div>;
}

/** Backtest › Idea families. `family` = the URL's ?family=<FAMILY-SIDE>: that family's full card opens on load. */
export function BacktestFamilies({family = null}) {
  const families = useBacktestFamilies();
  const body = families.data;
  const kpis = familyKpis({families: families.isError ? null : body, errors: {families: families.isError}});
  const [learn, setLearn] = useState(false);   // the shell's Learn mode (header ? menu), read once on mount
  useEffect(() => setLearn(readLearn()), []);
  const {cards: famCards, view} = familyCards(body, istStamp);
  const how = howToRead(body, view);
  const rows = familyRows(body);
  const check = certChecklist(body);
  const trend = trendMatrix(body);
  const issues = attention(body);
  const line = statusLine(body, istStamp);
  const help = <div data-testid="backtest-how">
    {how.lines.map(l => <p key={l} className={own.line} data-testid="backtest-how-line">{l}</p>)}
    <p className={own.line}>Each row: the average trade after costs over the long run (the gate&apos;s basis), signed and coloured; the bar shows that figure over the last 20 and 60 sessions and the long run (square), zero in the middle; * = a recent window below the certification minimum.</p>
    {how.recentNote ? <p className={own.line} data-testid="backtest-recent-note">{how.recentNote}</p> : null}
    {check.bar ? <p className={own.line}>{check.bar}</p> : null}
    {how.basis.map(b => <p key={b} className={own.line}>{b}</p>)}
    <Learn notes={how.learn} on={learn} />
  </div>;
  const results = !view ? (families.isError ? [{id: 'families', title: 'Idea families', state: 'na', reason: families.error?.message || 'Backtest results unavailable'}] : [])
    : view.unavailable ? [{id: 'families', title: 'Idea families', state: 'na', reason: view.unavailable}]
      : view.empty ? [{id: 'families', title: 'Idea families', body: <p className="ui-state">The latest run has no family results.</p>}]
        : [
          issues.length ? {id: 'attention', title: 'Needs a look', urgency: 'act', count: issues.length,
            chip: <Chip tone="act">{line.kind === 'rules' ? 'RULES CHANGED' : line.kind === 'partial' ? 'PARTIAL' : line.kind === 'current' ? 'CHECK' : 'NOT CURRENT'}</Chip>,
            body: <ul className={own.list} data-testid="backtest-attention">{issues.map(i => <li key={i.id} className={own.line} data-issue={i.id}>{i.text}</li>)}</ul>} : null,
          {id: 'families', title: 'Idea families, ranked', w: 2, urgency: 'info', count: rows.length, chip: <Chip tone="info">REPLAY</Chip>,
            body: <FamilyRows rows={rows} cards={famCards} basis={how.basis} learn={learn} />,
            footer: 'Long run, after costs · advisory (a past loss never holds a card) · a row opens the full card'},
          check.state === 'missing' ? null : check.state === 'na' ? {id: 'closest', title: 'Closest to certified', state: 'na', reason: check.reason}
            : {id: 'closest', title: 'Closest to certified', urgency: 'info', count: check.rows.length, chip: <Chip tone="info">REPLAY</Chip>,
              body: check.state === 'empty' ? <>{check.old ? <p className={own.line} data-testid="closest-old">{check.old}</p> : null}
                <p className={own.line} data-testid="closest-empty">Nothing is waiting on certification.</p></> : <Checklist v={check} />,
              full: check.more || check.basis ? <>{check.more ? <p className={own.line}>And {check.more} more further away.</p> : null}
                {check.basis ? <p className={own.line}>{check.basis}</p> : null}</> : undefined},
          trend ? {id: 'trend', title: 'Long run by market trend', urgency: 'info', chip: <Chip tone="info">REPLAY</Chip>,
            body: <table className={own.table} data-testid="backtest-trend"><thead><tr><th scope="col">Family</th>{trend.cols.map(c => <th key={c.id} scope="col">{c.label}</th>)}</tr></thead>
              <tbody>{trend.rows.map(r => <tr key={r.key}><th scope="row">{r.title}</th>{r.cells.map(c => <td key={c.id} title={c.trades ? `${c.trades} trades` : 'no trades'}><Fig text={c.text} tone={c.tone} /></td>)}</tr>)}</tbody></table>,
            footer: 'NIFTY daily trend at the previous close.'} : null,
        ].filter(Boolean);
  const top = view && !view.unavailable ? <StatusBar line={line} help={help} openKey={family} rows={rows} cards={famCards} basis={how.basis} learn={learn} /> : null;
  return <main className={own.screen} data-page="backtest-families" data-testid="backtest-families">
    <h1 className="ui-sr">Backtest · Idea families</h1>
    <PageLayout label="Backtest · Idea families" kpis={kpis} top={top} fill cards={families.status === 'pending' ? [] : results} />
  </main>;
}
