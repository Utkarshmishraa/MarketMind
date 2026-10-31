'use client';
// T-1398 (T-1394 section 3.5): the ONE detail drawer of the app. It slides over the page from the right (left of the
// Alert box), var(--drawer-w) wide (var(--drawer-w-wide) for a chart or a wide table), with no dim over the page: the
// page stays readable beside it. Focus moves into it, Tab stays inside, and focus goes back to the opener on close.
//
// T-1666 (owner 24 Oct 09:42, "model inside model - unable to read the data behind the model"): ONE drawer in the whole
// app at a time. The outermost <DrawerProvider> (the shell; a page rendered alone has its own) keeps the app's one
// drawer stack; every drawer of every page (KPIs, card titles, More, the Contract quick view, the Options charts,
// Dashboard research, Development tasks, the Desk) goes on it. A drawer opened from INSIDE the open drawer replaces it
// and keeps it on a short back stack: "‹ Back · Esc" returns to it with its state (it stays mounted) and its scroll.
// Esc on the first drawer closes it. A drawer opened from the page (or the rail) clears the stack.
// T-1942 (owner 26 Oct): a click outside the open drawer closes it (every drawer, the whole stack), unless that click
// itself opened, replaced or toggled a drawer, or the drawer holds text the user typed (a reason): then it stays open.
// A selection list that drives an open drawer marks itself `data-drawer-keep="<drawer ids>"`: a click there keeps those
// drawers open so they follow the selection (the Desk chart, T-1607), every other drawer still closes.
// T-1943 (owner 26 Oct; live 29 Oct: every drawer 489x732 even for 3 lines): the drawer is as tall as its content, at
// most the visible page area, and then its body scrolls (lib/ui-core/ui.css `.ui-drawer[data-open][role]`); facts in a
// drawer are KPI tiles (components/ui/FactTiles on lib/ui-core/fact-format.js factTile), never raw rows.
// Each DrawerProvider is also a place the drawer is drawn (the page's positioned box, so the page's own styles apply);
// only the place of the drawer on top draws one, so the DOM never holds two `.ui-drawer`.
//
// Two ways to show a drawer, both through this file only:
//   useDrawer().open({id, title, state, body}) — imperative (a KPI, a card title);
//   <DrawerEntry open id title state onClose>{body}</DrawerEntry> — declarative, for an owner that keeps the open state
//   itself (the Options chart drawers, the quick view); its body is rendered live from the owner's tree (a portal).
// Presentation only: the caller passes the title, the state chip and the body.
import {createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {closedBySameClick, holdsTypedText} from './Popover';

export interface DrawerContent {
  title: ReactNode;
  state?: ReactNode;
  body: ReactNode;
  /** a stable id of what is open (a KPI or card id), for tests and to toggle */
  id?: string;
  /** 'wide': a chart or a wide table (var(--drawer-w-wide)); the page still shows beside it */
  size?: 'wide';
}

interface DrawerApi { open: (content: DrawerContent) => void; close: () => void; openId: string | null }
const DrawerContext = createContext<DrawerApi>({open: () => {}, close: () => {}, openId: null});
export const useDrawer = () => useContext(DrawerContext);

/** How deep the back stack goes; the oldest drawer is closed beyond it. */
export const DRAWER_STACK_MAX = 5;
const FOCUSABLE = 'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
const useIso = typeof window === 'undefined' ? useEffect : useLayoutEffect;

interface Meta { id: string; size: string; place: string }
interface Entry extends Meta {
  key: string;
  el: HTMLDivElement;
  onClosed: () => void;
  opener: Element | null;
  scroll: Array<[Element, number, number]>;
}

interface StackApi {
  show: (key: string, meta: Meta, onClosed: () => void) => HTMLDivElement;
  update: (key: string, meta: Meta) => void;
  hide: (key: string) => void;
  back: () => void;
  closeAll: () => void;
  topId: () => string | null;
  fromInside: () => boolean;
  closedByOutside: (id: string) => boolean;
  setAside: (place: string, el: HTMLElement | null) => void;
}
const StackApiContext = createContext<StackApi | null>(null);
/** The click landed in a selection list that keeps drawer `id` open (its `data-drawer-keep` lists the id). */
function keeps(target: Node, id: string): boolean {
  const zone = (target instanceof Element ? target : target.parentElement)?.closest('[data-drawer-keep]');
  return Boolean(zone && (zone.getAttribute('data-drawer-keep') || '').split(/\s+/).includes(id));
}
const StackContext = createContext<Entry[]>([]);
const PlaceContext = createContext<string>('');
/** T-2428: a page scope already draws the closed drawer (idle) for everything below it, so a scope inside it (a page
 *  made of two templates: Market insight's options tool and its research details) draws none: one `.ui-drawer`. */
const IdleAboveContext = createContext(false);

function saveScroll(entry: Entry) {
  const out: Array<[Element, number, number]> = [];
  entry.el.querySelectorAll('*').forEach((node) => { if (node.scrollTop || node.scrollLeft) out.push([node, node.scrollTop, node.scrollLeft]); });
  entry.scroll = out;
}

/** The app's one drawer stack (the outermost DrawerProvider). */
function DrawerStack({children}: {children: ReactNode}) {
  const [stack, setStack] = useState<Entry[]>([]);
  const ref = useRef<Entry[]>([]);
  const asides = useRef(new Map<string, HTMLElement>());
  const last = useRef<{target: EventTarget | null; at: number; event: Event | null}>({target: null, at: 0, event: null});
  const focus = useRef<{el: Element | null; reveal: Entry | null; push: boolean} | null>(null);
  const outside = useRef<{id: string; target: EventTarget | null; event: Event} | null>(null);

  const openAside = useCallback(() => { const top = ref.current[ref.current.length - 1]; return top ? asides.current.get(top.place) || null : null; }, []);
  const commit = useCallback((next: Entry[], dropped: Entry[]) => {
    ref.current = next;
    setStack(next);
    dropped.forEach((e) => { try { e.onClosed(); } catch { /* the drawer is closed either way */ } });
  }, []);
  const inside = useCallback(() => {
    const {target, at} = last.current;
    const box = openAside();
    return Boolean(target && box && Date.now() - at < 1500 && box.contains(target as Node));
  }, [openAside]);
  const api = useMemo<StackApi>(() => ({
    show(key, meta, onClosed) {
      const now = ref.current;
      const had = now.find((e) => e.key === key);
      if (had) return had.el;
      const el = document.createElement('div');
      el.className = 'ui-drawer-panel';
      el.dataset.drawerPanel = meta.id;
      const entry: Entry = {...meta, key, el, onClosed, opener: document.activeElement, scroll: []};
      const fromInside = inside();
      last.current = {target: null, at: 0, event: null};
      let next: Entry[];
      let dropped: Entry[] = [];
      if (fromInside && now.length) {
        const top = now[now.length - 1];
        saveScroll(top);
        if (top.id === meta.id) { dropped = [top]; entry.opener = top.opener; next = [...now.slice(0, -1), entry]; }   // the same drawer again: in place
        else next = [...now, entry];
        if (next.length > DRAWER_STACK_MAX) { dropped.push(next[0]); next = next.slice(1); }
      } else { dropped = [...now].reverse(); next = [entry]; }   // from the page: the stack starts again
      focus.current = {el: null, reveal: null, push: true};
      commit(next, dropped);
      return el;
    },
    update(key, meta) {
      const e = ref.current.find((x) => x.key === key);
      if (!e || (e.id === meta.id && e.size === meta.size)) return;
      e.id = meta.id; e.size = meta.size; e.el.dataset.drawerPanel = meta.id;
      commit([...ref.current], []);
    },
    hide(key) {   // the owner closed its own drawer: the one under it (if any) comes back
      const now = ref.current;
      const i = now.findIndex((e) => e.key === key);
      if (i < 0) return;
      const gone = now[i];
      const next = now.filter((e) => e.key !== key);
      if (i === now.length - 1 && !focus.current?.push) focus.current = {el: gone.opener, reveal: next[next.length - 1] || null, push: false};
      commit(next, []);
    },
    back() {
      const now = ref.current;
      if (!now.length) return;
      const top = now[now.length - 1];
      const next = now.slice(0, -1);
      focus.current = {el: top.opener, reveal: next[next.length - 1] || null, push: false};
      commit(next, [top]);
    },
    closeAll() {
      const now = ref.current;
      if (!now.length) return;
      focus.current = {el: now[0].opener, reveal: null, push: false};
      commit([], [...now].reverse());
    },
    topId: () => ref.current[ref.current.length - 1]?.id || null,
    fromInside: inside,
    closedByOutside(id) {   // this very click closed drawer `id` from outside (its opener: a toggle)
      return closedBySameClick(outside.current, last.current, id);
    },
    setAside(place, el) { if (el) asides.current.set(place, el); else asides.current.delete(place); },
  }), [commit, inside]);

  // what was clicked or keyed last (capture: before the page's own handler opens a drawer)
  useEffect(() => {
    const mark = (event: Event) => { last.current = {target: event.target, at: Date.now(), event}; };
    document.addEventListener('click', mark, true);
    document.addEventListener('keydown', mark, true);
    return () => { document.removeEventListener('click', mark, true); document.removeEventListener('keydown', mark, true); };
  }, []);

  // after the places have drawn the top panel: its scroll comes back (Back) and focus moves (into it, or to the opener)
  useIso(() => {
    const f = focus.current;
    focus.current = null;
    if (!f) return undefined;
    if (f.reveal) f.reveal.scroll.forEach(([node, top, left]) => { node.scrollTop = top; node.scrollLeft = left; });
    if (f.push) {   // the new drawer's first control takes focus once its content is drawn (never scrolls the page)
      const frame = requestAnimationFrame(() => openAside()?.querySelector<HTMLElement>('[data-drawer-back], [data-drawer-close]')?.focus({preventScroll: true}));
      return () => cancelAnimationFrame(frame);
    }
    const back = f.el as HTMLElement | null;
    if (back && typeof back.focus === 'function' && back.isConnected) back.focus({preventScroll: true});
    return undefined;
  }, [stack]);

  const open = stack.length > 0;
  // a click outside the open drawer closes it, before the page's own handler runs (capture): a click on another
  // opener then opens that one on a fresh stack, and a click on the opener of the drawer it closed is that drawer's
  // toggle (DrawerScope.open asks closedByOutside and does not open it again)
  useEffect(() => {
    if (!open) return undefined;
    const onClick = (event: MouseEvent) => {
      const target = event.target as Node | null;
      const top = ref.current[ref.current.length - 1];
      const box = top ? asides.current.get(top.place) : null;
      if (!target || !top || !box || box.contains(target) || holdsTypedText(box) || keeps(target, top.id)) return;
      outside.current = {id: top.id, target, event};
      api.closeAll();
      focus.current = null;   // focus stays where the click went (the shared useDismiss rule), not back on the opener
    };
    document.addEventListener('click', onClick, true);
    return () => document.removeEventListener('click', onClick, true);
  }, [open, api]);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.stopPropagation(); event.preventDefault(); if (ref.current.length > 1) api.back(); else api.closeAll(); return; }
      const box = openAside();
      if (event.key !== 'Tab' || !box) return;   // focus stays inside while open
      const items = [...box.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((n) => n.getClientRects().length);
      if (!items.length) return;
      const first = items[0], lastItem = items[items.length - 1], at = document.activeElement;
      if (!box.contains(at)) { event.preventDefault(); first.focus(); }
      else if (event.shiftKey && at === first) { event.preventDefault(); lastItem.focus(); }
      else if (!event.shiftKey && at === lastItem) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, api, openAside]);

  return <StackApiContext.Provider value={api}><StackContext.Provider value={stack}>{children}</StackContext.Provider></StackApiContext.Provider>;
}

/**
 * Where a DrawerProvider draws the drawer: the one `.ui-drawer`, only while the drawer on top is from this place (or,
 * with nothing open, a closed one when `idle`, so it can slide in). Only the top panel is attached; the stacked ones
 * stay mounted (their React state) off the page until Back.
 */
function DrawerPlace({place, idle}: {place: string; idle: boolean}) {
  const api = useContext(StackApiContext) as StackApi;
  const stack = useContext(StackContext);
  const top = stack[stack.length - 1];
  const mine = top?.place === place;
  const panels = useRef<HTMLDivElement>(null);
  const aside = useCallback((el: HTMLElement | null) => api.setAside(place, el), [api, place]);
  useIso(() => {
    const box = panels.current;
    if (!box) return;
    const want = mine && top ? top.el : null;
    [...box.children].forEach((node) => { if (node !== want) box.removeChild(node); });
    if (want && want.parentNode !== box) box.appendChild(want);
  });
  if (!mine && (top || !idle)) return null;
  return (
    <aside ref={aside} className="ui-drawer" data-open={mine ? 'true' : 'false'} data-drawer={mine ? top.id : ''} data-size={mine && top.size ? top.size : undefined}
      data-depth={mine ? stack.length : 0} role="dialog" aria-modal="false" aria-hidden={mine ? undefined : true} aria-label="Details"
      {...(mine ? {} : {inert: ''} as Record<string, string>)}>
      <div ref={panels} className="ui-drawer-panels" />
    </aside>
  );
}

/** One drawer's head and body. `depth`: how many drawers are open (Back shows from 2). */
function Panel({title, state, depth, onBack, onClose, children}: {title: ReactNode; state?: ReactNode; depth: number; onBack: () => void; onClose: () => void; children: ReactNode}) {
  return (
    <>
      <div className="ui-drawer-head">
        {depth > 1 ? <button type="button" className="ui-btn ui-drawer-back" data-drawer-back onClick={onBack} title="Back to the drawer before (Esc)">‹ Back · Esc</button> : null}
        <h2 className="ui-drawer-title">{title}</h2>
        {state || null}
        <button type="button" className="ui-btn ui-drawer-close" data-drawer-close onClick={onClose} title={depth > 1 ? 'Close every drawer' : 'Close (Esc)'}>{depth > 1 ? 'Close' : 'Close · Esc'}</button>
      </div>
      <div className="ui-drawer-body">{children}</div>
    </>
  );
}

export interface DrawerEntryProps {
  open: boolean;
  id: string;
  title: ReactNode;
  state?: ReactNode;
  size?: 'wide';
  /** called when the drawer is closed from its own controls, by Esc / Back, or because another drawer replaced it */
  onClose: () => void;
  /** a change while open re-opens the drawer (a new contract in the quick view): from the page it clears the stack */
  openKey?: string | number;
  children?: ReactNode;
}

/**
 * A drawer whose open state the caller keeps. Its body is rendered in the caller's tree (live data, the caller's
 * context) and shown in the app's one drawer. Without a DrawerProvider above (a component rendered alone, a server
 * render) it draws the same drawer in place.
 */
export function DrawerEntry({open, id, title, state, size, onClose, openKey, children}: DrawerEntryProps) {
  const api = useContext(StackApiContext);
  const stack = useContext(StackContext);
  const place = useContext(PlaceContext);
  const key = useId();
  const [el, setEl] = useState<HTMLDivElement | null>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  const meta = useRef<Meta>({id, size: size || '', place});
  meta.current = {id, size: size || '', place};
  useIso(() => {
    if (!open || !api) return undefined;
    setEl(api.show(key, meta.current, () => closeRef.current()));
    return () => { api.hide(key); setEl(null); };
  }, [open, api, key, openKey]);
  useIso(() => { if (open && api) api.update(key, meta.current); }, [open, api, key, id, size]);
  if (!open) return null;
  if (api) return el ? createPortal(<Panel title={title} state={state} depth={stack.length} onBack={api.back} onClose={api.closeAll}>{children}</Panel>, el) : null;
  return (
    <aside className="ui-drawer" data-open="true" data-drawer={id} data-size={size || undefined} data-depth={1} role="dialog" aria-modal="false" aria-label="Details">
      <div className="ui-drawer-panels"><div className="ui-drawer-panel" data-drawer-panel={id}>
        <Panel title={title} state={state} depth={1} onBack={onClose} onClose={onClose}>{children}</Panel>
      </div></div>
    </aside>
  );
}

/** The scope of one DrawerProvider: useDrawer().open() of the cards and KPIs below it, and the place it draws. */
function DrawerScope({idle, children}: {idle: boolean; children: ReactNode}) {
  const api = useContext(StackApiContext) as StackApi;
  const idleAbove = useContext(IdleAboveContext);
  const stack = useContext(StackContext);
  const place = useId();
  const [items, setItems] = useState<Array<DrawerContent & {key: number}>>([]);
  const seq = useRef(0);
  const open = useCallback((next: DrawerContent) => {
    // the same drawer again from the page closes it (a toggle); from inside the drawer it is redrawn in place
    if (next.id && api.closedByOutside(next.id)) return;
    if (next.id && api.topId() === next.id && !api.fromInside()) { api.closeAll(); return; }
    seq.current += 1;
    const key = seq.current;
    setItems((cur) => [...cur, {...next, key}]);
  }, [api]);
  const close = useCallback(() => api.closeAll(), [api]);
  const openId = stack[stack.length - 1]?.id || null;
  const value = useMemo(() => ({open, close, openId}), [open, close, openId]);
  return (
    <PlaceContext.Provider value={place}>
      <IdleAboveContext.Provider value={idleAbove || idle}>
        <DrawerContext.Provider value={value}>
          {children}
          {items.map((it) => (
            <DrawerEntry key={it.key} open id={it.id || `drawer-${it.key}`} title={it.title} state={it.state} size={it.size}
              onClose={() => setItems((cur) => cur.filter((x) => x.key !== it.key))}>{it.body}</DrawerEntry>
          ))}
          <DrawerPlace place={place} idle={idle && !idleAbove} />
        </DrawerContext.Provider>
      </IdleAboveContext.Provider>
    </PlaceContext.Provider>
  );
}

/**
 * A drawer scope: the drawers opened below it are drawn here (inside this positioned box). The outermost one also keeps
 * the app's one drawer stack. `idle`: draw the closed drawer while nothing is open (a page; the shell passes false).
 */
export function DrawerProvider({children, idle = true}: {children: ReactNode; idle?: boolean}) {
  const api = useContext(StackApiContext);
  if (api) return <DrawerScope idle={idle}>{children}</DrawerScope>;
  return <DrawerStack><DrawerScope idle={idle}>{children}</DrawerScope></DrawerStack>;
}
