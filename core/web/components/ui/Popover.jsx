'use client';
// The ONE popover behaviour of the web app (live finding 23 Oct on f314c097: Dashboard "Events today (i)" and Trades "Why
// am I seeing this?" stayed open on Esc and on a click outside, and the Events note was cut off under the Sectors card).
// useDismiss: Esc closes and puts focus back on the opener; a press outside the popover closes it (focus stays where the
// press went). Popover: a button that opens one floating note, placed with position: fixed beside its button inside the
// viewport, so a card's own scroll box never clips it and it sits above the cards. It stays in the page's DOM (the page's
// colour tokens still apply). Presentation only: nothing here reads data or changes a setting.
import {useCallback, useEffect, useId, useLayoutEffect, useRef, useState} from 'react';

const GAP = 6, EDGE = 8;
const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

// T-1942 (owner 26 Oct): typed text is never lost to a stray click. A text field the user typed into that still holds
// text keeps its modal or drawer open on a click outside (Esc and the Close button still close it on purpose).
const TEXT_INPUTS = new Set(['', 'text', 'number', 'email', 'url', 'tel']);
const typed = typeof WeakSet === 'undefined' ? null : new WeakSet();
if (typed && typeof document !== 'undefined') {
  document.addEventListener('input', (event) => { if (event.target instanceof Element) typed.add(event.target); }, true);
}
/** True when `box` holds a text field the user typed into and that is not empty (a reason, a note). */
export function holdsTypedText(box) {
  if (!box || !typed) return false;
  return [...box.querySelectorAll('textarea, input')].some((el) => typed.has(el)
    && (el.tagName === 'TEXTAREA' || TEXT_INPUTS.has((el.getAttribute('type') || '').toLowerCase()))
    && String(el.value || '').trim() !== '');
}

const elementOf = (item) => (typeof item === 'string' ? (typeof document === 'undefined' ? null : document.querySelector(item)) : item?.current || null);

/** T-3938 (click audit 17 Nov 2026: the Status popover and the alerts panel stayed open on top of each other): the one
 *  window event an opening popover, menu or panel sends; every other open one closes on it. */
export const ONE_OPEN_EVENT = 'mm-popover-open';

/** One popover open at a time, however it was opened (a press, a key, a script): when `open` turns true this one says so
 *  and every other open one closes; while open it closes when another opens. */
export function useOneOpen(open, onClose) {
  const me = useRef(null);
  if (me.current === null) me.current = {};
  const latest = useRef(onClose);
  latest.current = onClose;
  useEffect(() => {
    if (!open || typeof window === 'undefined') return undefined;
    const onOther = (event) => { if (event.detail !== me.current) latest.current(); };
    try { window.dispatchEvent(new CustomEvent(ONE_OPEN_EVENT, {detail: me.current})); } catch { /* no event: Esc and outside still close */ }
    window.addEventListener(ONE_OPEN_EVENT, onOther);
    return () => window.removeEventListener(ONE_OPEN_EVENT, onOther);
  }, [open]);
}

/**
 * Esc (focus back to `returnTo`) and a press outside every element of `inside` close an open popover, menu or panel;
 * T-3938: so does another one opening (useOneOpen).
 * `inside` / `returnTo`: refs, or CSS selectors of elements another component draws (a trigger in the Strip).
 * A press outside does not close a panel that holds typed text (holdsTypedText); Esc does.
 */
export function useDismiss(open, onClose, inside, returnTo) {
  useOneOpen(open, onClose);
  const latest = useRef(onClose);
  latest.current = onClose;
  useEffect(() => {
    if (!open) return undefined;
    const within = (target) => target instanceof Node && inside.some((item) => elementOf(item)?.contains(target));
    const onDown = (event) => {
      if (within(event.target) || inside.some((item) => holdsTypedText(elementOf(item)))) return;
      latest.current();
    };
    const onKey = (event) => {
      if (event.key !== 'Escape') return;
      event.stopPropagation();   // Esc closes the popover only, not the drawer it sits in
      latest.current();
      elementOf(returnTo)?.focus({preventScroll: true});
    };
    document.addEventListener('pointerdown', onDown, true);
    document.addEventListener('keydown', onKey, true);
    return () => {
      document.removeEventListener('pointerdown', onDown, true);
      document.removeEventListener('keydown', onKey, true);
    };
  }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps
}

/** A drawer, dialog or open popover: a layer that handles its own Esc when the focus is inside it. */
export const OWN_ESC_LAYERS = '.ui-drawer[data-open="true"], [role="dialog"], [data-popover-panel]:not([hidden])';
const isElement = (node) => Boolean(node && typeof node.closest === 'function');

/** T-3907 follow-up (live 17 Nov 12:38: Esc left the alert panel open): does this key close the open non-modal panel?
 *  Esc does, wherever the focus is (the page, the panel, the header), whatever a page's own key handler did with it
 *  (the Ideas keys mark an Esc as handled); only a drawer, dialog or popover that holds the focus keeps its own Esc. Pure. */
export function panelEscape(event, panel) {
  if (!event || event.key !== 'Escape') return false;
  const target = event.target;
  if (panel && isElement(target) && panel.contains(target)) return true;
  return !(isElement(target) && target.closest(OWN_ESC_LAYERS));
}

/**
 * The shell's non-modal panel (the alert panel): Esc closes it wherever the focus is and puts the focus back on its
 * control; a press outside the panel, its control and any drawer, dialog or popover closes it (the focus stays where
 * the press went); opening it moves the focus into it. Listens on the window in the capture phase, before any page's
 * own keys, and an Esc it uses goes no further (one Esc closes one layer). `panel` = ref of the panel; `control` = a CSS
 * selector of its opener; `focusTarget` = a CSS selector inside the panel that takes the focus when it opens.
 */
export function useNonModalPanel(open, {panel, control, focusTarget, onClose}) {
  const latest = useRef(onClose);
  latest.current = onClose;
  useEffect(() => {
    if (!open || typeof window === 'undefined') return undefined;
    const home = typeof document === 'undefined' ? null : document;
    const into = focusTarget && home ? home.querySelector(focusTarget) : null;
    if (into && !(panel.current && home.activeElement && panel.current.contains(home.activeElement))) into.focus?.({preventScroll: true});
    const keep = (target) => isElement(target) && (Boolean(panel.current?.contains(target))
      || Boolean(target.closest(`${control}, .ui-drawer, [role="dialog"], [data-popover]`)));
    const onDown = (event) => { if (!keep(event.target)) latest.current('outside'); };
    const onKey = (event) => {
      if (!panelEscape(event, panel.current)) return;
      event.preventDefault();
      event.stopImmediatePropagation();   // no other window listener, and nothing further down, acts on this Esc
      latest.current('escape');
      if (home && control) home.querySelector(control)?.focus?.({preventScroll: true});
    };
    const capture = {capture: true};   // an options object: Node's EventTarget (the tests) ignores a bare `true` on removal
    window.addEventListener('pointerdown', onDown, capture);
    window.addEventListener('keydown', onKey, capture);
    return () => { window.removeEventListener('pointerdown', onDown, capture); window.removeEventListener('keydown', onKey, capture); };
  }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps
}

/** Where the panel goes: under its button (above when there is no room below), kept inside the viewport. */
export function placePanel(anchor, panel, view, align = 'start') {
  const width = Math.min(panel.width, view.width - 2 * EDGE);
  let left = align === 'end' ? anchor.right - width : anchor.left;
  left = Math.max(EDGE, Math.min(left, view.width - width - EDGE));
  let top = anchor.bottom + GAP;
  if (top + panel.height > view.height - EDGE && anchor.top - GAP - panel.height >= EDGE) top = anchor.top - GAP - panel.height;
  top = Math.max(EDGE, Math.min(top, view.height - panel.height - EDGE));
  return {left: Math.round(left), top: Math.round(top)};
}

/**
 * One button + its floating note. `children` may be a function (close) => node, for a Close button inside.
 * `width` is the note's widest size in px (never wider than the viewport). `keepMounted`: the closed note stays in the page,
 * hidden (its words remain in the page's text for readers and search, as the Options ⓘ always did).
 */
export default function Popover({label, trigger, title, triggerClassName, panelClassName, wrapClassName, id, role = 'note',
  align = 'start', width = 320, keepMounted = false, triggerProps = {}, panelProps = {}, wrapProps = {}, children}) {
  const auto = useId();
  const panelId = id || `pop-${auto.replace(/:/g, '')}`;
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const wrap = useRef(null), button = useRef(null), panel = useRef(null);
  const close = useCallback(() => setOpen(false), []);
  const closeAndReturn = useCallback(() => { setOpen(false); button.current?.focus({preventScroll: true}); }, []);
  useDismiss(open, close, [wrap], button);
  const place = useCallback(() => {
    if (!button.current || !panel.current) return;
    const r = panel.current.getBoundingClientRect();
    setPos(placePanel(button.current.getBoundingClientRect(), {width: r.width, height: r.height}, {width: window.innerWidth, height: window.innerHeight}, align));
  }, [align]);
  useIsoLayoutEffect(() => {
    if (!open) { setPos(null); return undefined; }
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => { window.removeEventListener('resize', place); window.removeEventListener('scroll', place, true); };
  }, [open, place]);
  const style = {position: 'fixed', zIndex: 1000, margin: 0, right: 'auto', bottom: 'auto', boxSizing: 'border-box',
    width: `min(${width}px, calc(100vw - ${2 * EDGE}px))`, maxHeight: `calc(100vh - ${2 * EDGE}px)`, overflowY: 'auto',
    whiteSpace: 'normal', overflowWrap: 'anywhere',
    ...(pos ? {left: pos.left, top: pos.top} : {left: 0, top: 0, visibility: 'hidden'})};
  return (
    <span className={wrapClassName} ref={wrap} data-popover {...wrapProps}>
      <button type="button" ref={button} className={triggerClassName} aria-label={label} title={title} aria-expanded={open}
        aria-controls={panelId} onClick={() => setOpen((value) => !value)} {...triggerProps}>{trigger}</button>
      {open || keepMounted ? <span id={panelId} ref={panel} role={role} className={panelClassName} data-popover-panel hidden={!open}
        style={open ? style : undefined} {...panelProps}>{typeof children === 'function' ? children(closeAndReturn) : children}</span> : null}
    </span>
  );
}
