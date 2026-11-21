'use client';
// Owner 16 Nov 2026 (Ideas redesign by alert kind): the switcher above the Ideas list: Index options · Stock options ·
// Stocks · Strategies and hedges · All, each with its live count; inside a kind, its side chips and the indices or
// stocks it covers. Owner 17 Nov 2026 ("why so many buttons now here": ~50 underlying chips and "Buy puts 0" above the
// first card): two rows at most on a wide screen: the kinds (with `tail`: My strategy only, Keys and tour), then the
// sides that have ideas and the underlyings (the top few as chips, a find box for the rest when there are many). What a
// kind watches and the sides it does not produce are the kind chip's tooltip, and are said in place only when the kind is
// empty. Every word is served (core/ideas/desk_view_kinds.py) or ./kinds.js. Presentation only.
import {useId, useState} from 'react';
import EmptyState from '@/components/ui/EmptyState';
import ChoiceChips from '@/components/ui/ChoiceChips';
import {KINDS, emptyLine, findWords, kindCounts, kindHelp, kindSections, notProduced, sideChips, underChips, underControl,
  visibleSides} from './kinds';
import styles from './DeskView.module.css';

/** T-4265: '13 watching' only for the rows in the Watch band; the rest are in the Info list: '4 watching, 9 in Info, no side yet'. */
const noSideWords = ({waiting, watching = 0}) => `${[watching ? `${watching} watching` : '', waiting - watching ? `${waiting - watching} in Info` : ''].filter(Boolean).join(', ')}, no side yet`;
const rowsIn = sections => sections.reduce((n, s) => n + s.rows.length, 0);

/** The find box over many underlyings: type a name, pick it from the list (each with its count). */
function UnderFind({kind, names, onPick}) {
  const id = useId();
  const [text, setText] = useState('');
  const pick = (value) => {
    const v = String(value || '').trim().toUpperCase();
    const hit = names.find(u => u.id.toUpperCase() === v || String(u.label).toUpperCase() === v);
    if (hit) { onPick(hit.id); setText(''); } else setText(value);
  };
  const words = findWords(kind, names.length);
  return <span className={styles.find}>
    <input type="search" list={id} value={text} placeholder={words} aria-label={words} autoComplete="off"
      data-testid="desk-under-find" onChange={(e) => pick(e.target.value)} />
    {/* T-3926: the list offers each name as the page writes it ("NIFTY Next 50"), never only its raw code */}
    <datalist id={id}>{names.map(u => <option key={u.id} value={u.label} label={`${u.label} · ${u.n}`} />)}</datalist>
  </span>;
}

export default function KindSwitcher({sections, catalogue, kind = 'all', side = 'all', under = 'all', onChoose, tail = null, thin = []}) {
  const counts = kindCounts(sections);
  const k = catalogue?.[kind] || null;
  const sides = k ? sideChips(sections, catalogue, kind, under) : {chips: [], waiting: 0};
  // T-3926: the side row is decided on the whole kind, so it stays in place when an underlying is chosen
  const kindSides = k && under !== 'all' ? sideChips(sections, catalogue, kind, 'all') : sides;
  const drawnSides = visibleSides(sides.chips, side, kindSides.chips);
  const unders = underControl(k ? underChips(sections, catalogue, kind, side) : [], under);
  const shown = rowsIn(kindSections(sections, kind, side, under));
  const line = emptyLine(catalogue, kind, side, shown);
  const gaps = k && !shown ? notProduced(catalogue, kind) : [];   // said in place only when the kind shows nothing
  const noSide = sides.waiting && side === 'all' ? <span className={styles.dim} data-testid="desk-no-side">{noSideWords(sides)}</span> : null;
  const underChoices = [{id: 'all', label: 'All', data: {'data-under': 'all'}},
    ...unders.chips.map(u => ({id: u.id, label: u.label, count: u.n, data: {'data-under': u.id}}))];
  const hasUnders = unders.chips.length || unders.find;
  return <div className={styles.kinds} data-testid="desk-kinds" data-kind={kind}>
    <ChoiceChips label="Kind of idea" testId="desk-kind-switcher" value={kind} extra={tail}
      choices={KINDS.map(([id, label]) => ({id, label, count: counts[id], title: kindHelp(catalogue, id), data: {'data-kind': id}}))}
      onChoose={(id) => onChoose({kind: id, side: 'all', under: 'all'})} />
    {/* T-4056 reopened (live 19 Nov 2026: the first group's head sat at 175 / 231 / 279 / 302 px by the choice, because the
        side and underlying row came and went): the row is always there, one line high at least, so nothing below it moves */}
    <div className={styles.filterRow} data-testid="desk-filter-row">
      {!k ? <span className={styles.dim} data-testid="desk-filter-hint">Choose a kind above to filter it by side and by index or stock.</span> : null}
      {k && (drawnSides.length || hasUnders || noSide) ? <>
      {drawnSides.length ? <ChoiceChips label="Side" testId="desk-side-chips" value={side} onChoose={(id) => onChoose({side: id})}
        choices={[{id: 'all', label: 'Every side', count: rowsIn(kindSections(sections, kind, 'all', under)), data: {'data-side': 'all'}},
          ...drawnSides.map(s => ({id: s.id, label: s.label, count: s.produced ? s.n : null, note: s.produced ? null : 'not yet',
            title: s.produced ? undefined : s.line, data: {'data-side': s.id, 'data-produced': s.produced ? undefined : 'no'}}))]} /> : null}
      {noSide}
      {hasUnders ? <ChoiceChips label="Covers" testId="desk-under-chips" value={under} onChoose={(id) => onChoose({under: id})}
        choices={underChoices}
        extra={<>
          {unders.picked ? <button type="button" className="ui-btn" aria-pressed="true" data-under={unders.picked.id} data-testid="desk-under-picked"
            title="Show every underlying again" aria-label={`${unders.picked.label}: show every underlying again`}
            onClick={() => onChoose({under: 'all'})}>{unders.picked.label} <span className="num">{unders.picked.n}</span> ×</button> : null}
          {unders.find ? <UnderFind kind={kind} names={unders.find} onPick={(id) => onChoose({under: id})} /> : null}
        </>} /> : null}
      </> : null}
    </div>
    {/* T-4006: an index whose option ideas were cut for a thin quote says so once, from the server's own reasons */}
    {thin.length ? <div data-testid="desk-thin-indices">{thin.map(t => <p key={t.id} className={styles.dim} data-under={t.id}>{t.text}</p>)}</div> : null}
    {gaps.length ? <div data-testid="desk-kind-gaps">{gaps.map(g => <p key={g} className={styles.dim}>{g}</p>)}</div> : null}
    {line ? <div data-testid="desk-kind-empty"><EmptyState title={line} /></div> : null}
  </div>;
}
