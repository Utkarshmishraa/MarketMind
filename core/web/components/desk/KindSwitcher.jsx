'use client';
// Owner 16 Nov 2026 (Ideas redesign by alert kind): the switcher above the Ideas list: Index options · Stock options ·
// Stocks · Strategies and hedges · All, each with its live count; inside a kind, what it watches, its side chips (a side
// MarketMind does not produce is still drawn and says so) and the indices or stocks it covers. The buttons wrap on a
// narrow screen, so nothing is cut off. Every word is served (core/ideas/desk_view_kinds.py) or ./kinds.js. Presentation only.
import EmptyState from '@/components/ui/EmptyState';
import {KINDS, emptyLine, kindCounts, kindSections, notProduced, sideChips, underChips} from './kinds';
import styles from './DeskView.module.css';

const rowsIn = sections => sections.reduce((n, s) => n + s.rows.length, 0);

export default function KindSwitcher({sections, catalogue, kind = 'all', side = 'all', under = 'all', onChoose}) {
  const counts = kindCounts(sections);
  const k = catalogue?.[kind] || null;
  const sides = k ? sideChips(sections, catalogue, kind, under) : {chips: [], waiting: 0};
  const unders = k ? underChips(sections, catalogue, kind, side) : [];
  const shown = rowsIn(kindSections(sections, kind, side, under));
  const line = emptyLine(catalogue, kind, side, shown);
  const gaps = k ? notProduced(catalogue, kind) : [];
  // WP-1: replace the three button rows with the shared tabs / chips pattern once it lands (same buttons, same words)
  return <div className={styles.kinds} data-testid="desk-kinds" data-kind={kind}>
    <div role="group" aria-label="Kind of idea" className={styles.segRow} data-testid="desk-kind-switcher">
      {KINDS.map(([id, label]) => <button key={id} type="button" className="ui-btn" aria-pressed={kind === id} data-kind={id}
        onClick={() => onChoose({kind: id, side: 'all', under: 'all'})}>{label} <span className="num">{counts[id]}</span></button>)}
    </div>
    {k ? <>
      {k.watches ? <p className={styles.dim} data-testid="desk-kind-watches">{k.watches}</p> : null}
      <div role="group" aria-label="Side" className={styles.segRow} data-testid="desk-side-chips">
        <button type="button" className="ui-btn" aria-pressed={side === 'all'} data-side="all" onClick={() => onChoose({side: 'all'})}>
          Every side <span className="num">{rowsIn(kindSections(sections, kind, 'all', under))}</span></button>
        {sides.chips.map(s => <button key={s.id} type="button" className="ui-btn" aria-pressed={side === s.id} data-side={s.id}
          data-produced={s.produced ? undefined : 'no'} title={s.produced ? undefined : s.line} onClick={() => onChoose({side: s.id})}>
          {s.label} {s.produced ? <span className="num">{s.n}</span> : <span className={styles.dim}>not yet</span>}</button>)}
        {sides.waiting && side === 'all' ? <span className={styles.dim} data-testid="desk-no-side">{`${sides.waiting} watching, no side yet`}</span> : null}
      </div>
      {unders.length ? <div role="group" aria-label="Covers" className={styles.segRow} data-testid="desk-under-chips">
        <button type="button" className="ui-btn" aria-pressed={under === 'all'} data-under="all" onClick={() => onChoose({under: 'all'})}>All</button>
        {unders.map(u => <button key={u.id} type="button" className="ui-btn" aria-pressed={under === u.id} data-under={u.id}
          onClick={() => onChoose({under: u.id})}>{u.label} <span className="num">{u.n}</span></button>)}
      </div> : null}
      {gaps.length && side === 'all' ? <div data-testid="desk-kind-gaps">{gaps.map(g => <p key={g} className={styles.dim}>{g}</p>)}</div> : null}
    </> : null}
    {line ? <div data-testid="desk-kind-empty"><EmptyState title={line} /></div> : null}
  </div>;
}
