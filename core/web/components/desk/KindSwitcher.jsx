'use client';
// Owner 16 Nov 2026 (Ideas redesign by alert kind): the switcher above the Ideas list: Index options · Stock options ·
// Stocks · Strategies and hedges · All, each with its live count; inside a kind, what it watches, its side chips (a side
// MarketMind does not produce is still drawn and says so) and the indices or stocks it covers. The buttons wrap on a
// narrow screen, so nothing is cut off. Every word is served (core/ideas/desk_view_kinds.py) or ./kinds.js. Presentation only.
import EmptyState from '@/components/ui/EmptyState';
import ChoiceChips from '@/components/ui/ChoiceChips';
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
  // the three rows are the shared choice chips (components/ui/ChoiceChips): same buttons, same words
  return <div className={styles.kinds} data-testid="desk-kinds" data-kind={kind}>
    <ChoiceChips label="Kind of idea" testId="desk-kind-switcher" value={kind}
      choices={KINDS.map(([id, label]) => ({id, label, count: counts[id], data: {'data-kind': id}}))}
      onChoose={(id) => onChoose({kind: id, side: 'all', under: 'all'})} />
    {k ? <>
      {k.watches ? <p className={styles.dim} data-testid="desk-kind-watches">{k.watches}</p> : null}
      <ChoiceChips label="Side" testId="desk-side-chips" value={side} onChoose={(id) => onChoose({side: id})}
        choices={[{id: 'all', label: 'Every side', count: rowsIn(kindSections(sections, kind, 'all', under)), data: {'data-side': 'all'}},
          ...sides.chips.map(s => ({id: s.id, label: s.label, count: s.produced ? s.n : null, note: s.produced ? null : 'not yet',
            title: s.produced ? undefined : s.line, data: {'data-side': s.id, 'data-produced': s.produced ? undefined : 'no'}}))]}
        extra={sides.waiting && side === 'all' ? <span className={styles.dim} data-testid="desk-no-side">{`${sides.waiting} watching, no side yet`}</span> : null} />
      {unders.length ? <ChoiceChips label="Covers" testId="desk-under-chips" value={under} onChoose={(id) => onChoose({under: id})}
        choices={[{id: 'all', label: 'All', data: {'data-under': 'all'}}, ...unders.map(u => ({id: u.id, label: u.label, count: u.n, data: {'data-under': u.id}}))]} /> : null}
      {gaps.length && side === 'all' ? <div data-testid="desk-kind-gaps">{gaps.map(g => <p key={g} className={styles.dim}>{g}</p>)}</div> : null}
    </> : null}
    {line ? <div data-testid="desk-kind-empty"><EmptyState title={line} /></div> : null}
  </div>;
}
