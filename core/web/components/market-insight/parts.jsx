'use client';
import { DrawerEntry, useDrawer } from '@/components/ui/Drawer';
import s from './InsightScreen.module.css';
import { glossaryEntry } from '@/lib/glossary';
import { CHAIN_SECTION, DRAWERS, freshChip } from './model';
import { plainNode } from '@/components/ui/plain-node';
import Popover from '@/components/ui/Popover';
import { CARD_MEANINGS, termLine } from './page-words';

export function Pill({ tone, children, title }) {
  return <span className={s.pill} data-tone={tone} title={title}>{children}</span>;
}

/** T-895: data age and state as a glyph + word + age ("● LIVE 30 s", "⏸ STALE 4 min", "◷ CLOSED · as of 10:04"). */
export function Fresh({ st, data, staleAfter = null }) {
  const c = freshChip(st, data, { staleAfter });
  return <span className={s.fresh} data-fresh data-state={c.state} data-ageing={c.ageing || undefined} title={c.title || undefined}>{c.text}</span>;
}

/** A labelled value class that is not market data: MODEL (computed here or by the service from a model), TEST. */
export function Tag({ kind = 'MODEL', title }) {
  return <span className={s.fresh} data-fresh data-state={kind} title={title}>◆ {kind}</span>;
}

/**
 * T-895: the explanation behind a short label, on the shared popover (components/ui/Popover): closed it takes 24 px; open,
 * its text floats above the cards beside it, inside the viewport. Esc and a click outside close it; focus returns to the ⓘ.
 */
export function Info({ label, children, align = 'left' }) {
  return (
    <Popover wrapClassName={s.info} wrapProps={{ 'data-info': true }} triggerClassName={`${s.infoBtn} ui-plain`} panelClassName={s.infoPop}
      label={`About: ${label}`} title={typeof children === 'string' ? children : label} trigger="ⓘ" align={align === 'right' ? 'end' : 'start'} keepMounted>
      {plainNode(children)}
    </Popover>
  );
}

export function Seg({ label, value, options, onChange }) {
  return (
    <div className={s.seg} role="group" aria-label={label}>
      {options.map(([v, text]) => <button key={String(v)} type="button" aria-pressed={v === value} onClick={() => onChange && onChange(v)}>{text}</button>)}
    </div>
  );
}

/** A dotted glossary term: opens the one glossary card. */
export function Term({ id, onOpen, children }) {
  const g = glossaryEntry(id);
  if (!g) return children || null;
  return <button type="button" className={s.link} onClick={() => onOpen && onOpen(id)} data-term={id}>{children || g.term}</button>;
}

/** The closed form of a chart drawer: a description and an "Open chart" button. Nothing is fetched here. */
export function DrawerLauncher({ id, onOpen, note }) {
  const d = DRAWERS[id];
  // T-895: one compact button; what it opens, and where it came from, is its tooltip and accessible description
  return (
    <span className={s.launcher} data-drawer-launcher={id}>
      <button type="button" className={s.toolBtn} onClick={() => onOpen(id)} aria-haspopup="dialog"
        title={`${d.title}: ${d.desc}${note ? ` ${note}` : ''} (from ${d.from} · reference only)`}>
        <span aria-hidden="true">{d.icon || '▤'}</span> {d.short || d.title}
      </button>
    </span>
  );
}

/** Owner 16 Nov 2026: the Full option chain button. It opens the chain's own section below the cards (never a popup);
 *  pressed inside a card's drawer it closes that drawer first, so the section it scrolls to is in view. */
export function ChainLauncher({ onOpen }) {
  const drawer = useDrawer();
  const d = CHAIN_SECTION;
  return (
    <span className={s.launcher} data-chain-launcher="">
      <button type="button" className={s.toolBtn} onClick={() => { drawer.close(); onOpen(); }}
        aria-controls="option-chain-section" title={`${d.title}: ${d.desc} (from ${d.from} · reference only)`}>
        <span aria-hidden="true">{d.icon}</span> {d.short}
      </button>
    </span>
  );
}

/** T-895 key facts: one row of label / value / short line cells (64 px), the answer to the open question. */
export function Facts({ items }) {
  return (
    <dl className={`${s.facts} fit-grid`} data-testid="mi-facts">
      {items.filter(Boolean).map(f => (
        <div key={f.label} className={s.fact} title={f.title || (typeof f.sub === 'string' ? f.sub : undefined)} data-fact={f.id || undefined}>
          <dt>{f.label}</dt>
          <dd className={s.factValue}>{f.value}</dd>
          <dd className={s.factSub}>{f.sub ?? '\u00a0'}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * The open form: the chart in the app's one drawer (ui/Drawer, T-1666: never a second overlay over a card drawer; opened
 * from inside a drawer it stacks and Back returns). `children` is a render function, called only while open, so no
 * chart instance, library import or candle request exists before the user asks for it. Esc closes (or goes back).
 */
export function ChartDrawer({ id, open, onClose, children }) {
  const d = DRAWERS[id] || { title: 'Chart', from: '' };
  return (
    <DrawerEntry open={open} id={id} size="wide" onClose={onClose} title={d.title}
      state={<span className="ui-state">from {d.from} · Reference only. Kite-derived.</span>}>
      {open ? (typeof children === 'function' ? children() : children) : null}
    </DrawerEntry>
  );
}

/** T-3403: the card's one "what this means for you" line, first under its title (page-words.js CARD_MEANINGS). */
export function MeaningLine({ id }) {
  const m = CARD_MEANINGS[id];
  return m ? <p className={s.cardMeaning} data-meaning={id}>{m.meaning}</p> : null;
}

/** T-3403: the plain line of each option term this card is the first to say (page-words.js firstUses). */
export function TermNotes({ ids }) {
  const lines = (ids || []).map(id => [id, termLine(id)]).filter(([, t]) => t);
  return lines.length ? <ul className={s.termNotes} data-term-notes="">
    {lines.map(([id, t]) => <li key={id} data-term-note={id}>{t}</li>)}
  </ul> : null;
}

export function GlossaryCard({ id, onClose }) {
  const g = glossaryEntry(id);
  if (!g) return null;
  return (
    <aside className={s.glossCard} role="dialog" aria-label={`Glossary: ${g.term}`}>
      <h3>{g.term}</h3>
      <p style={{ margin: 0 }}>{g.text}</p>
      <button type="button" className={s.btn} onClick={onClose}>Close</button>
    </aside>
  );
}
