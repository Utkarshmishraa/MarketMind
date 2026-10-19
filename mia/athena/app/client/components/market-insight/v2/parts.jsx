'use client';
import { useEffect, useRef } from 'react';
import s from './MarketInsightV2.module.css';
import { GLOSSARY, TOUR } from './teach';
import { DRAWERS, ageText, freshChip } from './model';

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
 * T-895: the explanation behind a short label. A native disclosure (no state): closed it takes 24 px; open, its text floats
 * over the content beside it. Esc and a click outside close it (MarketInsightV2). The text stays in the page for readers.
 */
export function Info({ label, children, align = 'left' }) {
  function keepPopupOnScreen(event) {
    const details = event.currentTarget;
    if (!details.open) return;
    const popup = details.querySelector(`.${s.infoPop}`);
    if (!popup) return;
    const anchor = details.getBoundingClientRect();
    const width = Math.min(320, window.innerWidth * 0.8);
    const roomRight = Math.max(0, window.innerWidth - anchor.left - 12);
    const roomLeft = Math.max(0, anchor.right - 12);
    let side = align;
    if (side === 'left' && roomRight < width && roomLeft > roomRight) side = 'right';
    if (side === 'right' && roomLeft < width && roomRight > roomLeft) side = 'left';
    const room = side === 'right' ? roomLeft : roomRight;
    details.dataset.align = side;
    popup.style.setProperty('--info-pop-width', `${Math.min(width, room)}px`);
  }
  return (
    <details className={s.info} data-info data-align={align} onToggle={keepPopupOnScreen}>
      <summary aria-label={`About: ${label}`} title={typeof children === 'string' ? children : label}>ⓘ</summary>
      <div className={s.infoPop} role="note">{children}</div>
    </details>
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
  const g = GLOSSARY[id];
  if (!g) return children || null;
  return <button type="button" className={s.link} onClick={() => onOpen && onOpen(id)} data-term={id}>{children || g.label}</button>;
}

export function Kv({ rows }) {
  return (
    <dl className={s.kv}>
      {rows.filter(Boolean).map(([k, v, cls, tip]) => <div key={k}><dt title={tip}>{k}</dt><dd className={cls ? s[cls] : undefined}>{v}</dd></div>)}
    </dl>
  );
}

export function Card({ title, from, actions, children, className }) {
  return (
    <section className={`${s.card} ${className || ''}`}>
      {(title || from || actions) && (
        <h3 className={s.cardHead}>
          {title}{from ? <span className={s.from}>from {from}</span> : null}
          {actions ? <span className={s.grow} /> : null}{actions}
        </h3>
      )}
      {children}
    </section>
  );
}

/** One factual answer, its source and age, "why these readings?", the Learn line and the glossary terms. */
export function AnswerCard({ title, lead, meta, teach, learn, whyOpen, onWhy, onTerm, tour }) {
  return (
    <section className={`${s.card} ${s.answer} ${tour ? s.tourTarget : ''}`} data-tour="answer" aria-labelledby="mi-answer-title">
      <h2 className={s.answerTitle} id="mi-answer-title">
        <span>{title}</span>
        <button type="button" className={s.whyBtn} aria-expanded={whyOpen} onClick={onWhy}>why these readings?</button>
      </h2>
      <p className={s.lead}>{lead}</p>
      {whyOpen ? <p className={s.caveat}>{teach.why}</p> : null}
      {learn ? <div className={s.learnLine}><strong>Learn:</strong> {teach.learn}</div> : null}
      <div className={s.terms}>Terms: {teach.terms.map(t => <Term key={t} id={t} onOpen={onTerm} />)}</div>
      <div className={s.meta}>{meta} · Readings are context, never a recommendation.</div>
    </section>
  );
}

export function StateLine({ st, extra }) {
  if (!st) return null;
  const tone = st.kind === 'LIVE' ? 'ok' : st.kind === 'UNAVAILABLE' ? 'crit' : st.kind === 'LOADING' || st.kind === 'CLOSED' ? undefined : 'act';
  return <span className={s.meta} title={st.title}><Pill tone={tone}>{st.kind === 'LIVE' ? 'LIVE' : st.label}</Pill> {ageText(st)}{st.detail && st.kind === 'UNAVAILABLE' ? ` · ${st.detail}` : ''}{extra}</span>;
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

/** T-895 key facts: one row of label / value / short line cells (64 px), the answer to the open question. */
export function Facts({ items, tour }) {
  return (
    <dl className={`${s.facts} ${tour ? s.tourTarget : ''}`} data-testid="mi-facts" data-tour="answer">
      {items.filter(Boolean).map(f => (
        <div key={f.label} className={s.fact} title={f.title || (typeof f.sub === 'string' ? f.sub : undefined)} data-fact={f.id || undefined}>
          <dt>{f.label}</dt>
          <dd className={`${s.factValue} ${f.tone ? s[f.tone] : ''}`}>{f.value}</dd>
          <dd className={s.factSub}>{f.sub ?? '\u00a0'}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * The open form: an overlay with the chart. `children` is a render function, called only while open, so no chart
 * instance, library import or candle request exists before the user asks for it. Esc closes.
 */
export function ChartDrawer({ id, open, onClose, children }) {
  const dialogRef = useRef(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    if (!open) return undefined;
    const opener = document.activeElement;
    dialogRef.current?.querySelector('button')?.focus();
    const onKey = e => {
      if (e.key === 'Escape') {
        e.preventDefault();
        closeRef.current();
        return;
      }
      if (e.key !== 'Tab') return;
      const controls = [...(dialogRef.current?.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])') || [])]
        .filter(el => el.getClientRects().length > 0);
      if (!controls.length) {
        e.preventDefault();
        dialogRef.current?.focus();
        return;
      }
      const first = controls[0], last = controls[controls.length - 1];
      if (e.shiftKey && (document.activeElement === first || !dialogRef.current?.contains(document.activeElement))) {
        e.preventDefault(); last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !dialogRef.current?.contains(document.activeElement))) {
        e.preventDefault(); first.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, [open]);
  if (!open) return null;
  const d = DRAWERS[id] || { title: 'Chart', from: '' };
  return (
    <>
      <div className={s.drawerScrim} onClick={onClose} aria-hidden="true" />
      <div ref={dialogRef} className={s.drawer} role="dialog" aria-modal="true" aria-labelledby={`mi-drawer-title-${id}`} tabIndex={-1} data-drawer={id}>
        <div className={s.drawerHead}>
          <h2 id={`mi-drawer-title-${id}`}>{d.title}</h2><span className={s.from}>from {d.from}</span>
          <span className={s.meta}>Reference only. Kite-derived. Esc closes.</span>
          <button type="button" className={s.btn} onClick={onClose}>Close chart</button>
        </div>
        <div className={s.drawerBody}>{typeof children === 'function' ? children() : children}</div>
      </div>
    </>
  );
}

export function GlossaryCard({ id, onClose }) {
  const g = GLOSSARY[id];
  if (!g) return null;
  return (
    <aside className={s.glossCard} role="dialog" aria-label={`Glossary: ${g.label}`}>
      <h3>{g.label}</h3>
      <p style={{ margin: 0 }}>{g.plain}</p>
      <p style={{ margin: 0 }}><strong>In MarketMind:</strong> {g.product}</p>
      <p className={s.caveat}>Source: {g.source}</p>
      <button type="button" className={s.btn} onClick={onClose}>Close</button>
    </aside>
  );
}

export function TourBanner({ step, onNext, onSkip }) {
  if (!step) return null;
  const t = TOUR[step - 1];
  return (
    <div className={s.banner} data-tone="learn" role="status">
      <strong>Tour {step} of {TOUR.length}</strong><span className={s.grow}>{t.text}</span>
      <button type="button" className={s.btn} onClick={onNext}>{step >= TOUR.length ? 'Done' : 'Next'}</button>
      <button type="button" className={s.btn} onClick={onSkip}>Skip</button>
    </div>
  );
}
