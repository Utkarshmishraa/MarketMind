'use client';
// T-1398 (T-1394 section 3.5): the ONE detail drawer. It slides over the page content from the right (left of the
// Alert box), var(--drawer-w) wide; Esc or "Close · Esc" closes it; focus moves into it and back to the opener. One
// drawer at a time: KPIs, card titles and More cards open it through useDrawer() of the nearest DrawerProvider (the
// page template, ui/PageLayout). Presentation only: the caller passes the title, the state chip and the body.
import {createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode} from 'react';

export interface DrawerContent {
  title: ReactNode;
  state?: ReactNode;
  body: ReactNode;
  /** a stable id of what is open (a KPI or card id), for tests and to toggle */
  id?: string;
}

interface DrawerApi { open: (content: DrawerContent) => void; close: () => void; openId: string | null }
const DrawerContext = createContext<DrawerApi>({open: () => {}, close: () => {}, openId: null});
export const useDrawer = () => useContext(DrawerContext);

export function Drawer({content, onClose}: {content: DrawerContent | null; onClose: () => void}) {
  const ref = useRef<HTMLElement>(null);
  const opener = useRef<Element | null>(null);
  const open = Boolean(content);
  useEffect(() => {
    if (!open) return undefined;
    opener.current = document.activeElement;
    const frame = requestAnimationFrame(() => ref.current?.querySelector<HTMLElement>('[data-drawer-close]')?.focus({preventScroll: true}));   // never scrolls the page
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.stopPropagation(); onClose(); return; }
      if (event.key !== 'Tab' || !ref.current) return;   // focus stays inside while open
      const items = [...ref.current.querySelectorAll<HTMLElement>('button, a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])')];
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener('keydown', onKey);
      const back = opener.current as HTMLElement | null;
      if (back && typeof back.focus === 'function' && document.contains(back)) back.focus({preventScroll: true});
    };
  }, [open, onClose]);
  return (
    <aside ref={ref} className="ui-drawer" data-open={open ? 'true' : 'false'} data-drawer={content?.id || ''} role="dialog"
      aria-modal="false" aria-hidden={open ? undefined : true} aria-label="Details" {...(open ? {} : {inert: ''} as Record<string, string>)}>
      {content ? (
        <>
          <div className="ui-drawer-head">
            <h2 className="ui-drawer-title">{content.title}</h2>
            {content.state || null}
            <button type="button" className="ui-btn ui-drawer-close" data-drawer-close onClick={onClose} title="Close (Esc)">Close · Esc</button>
          </div>
          <div className="ui-drawer-body">{content.body}</div>
        </>
      ) : null}
    </aside>
  );
}

/** Holds the one drawer of a page and renders it after its children (inside the page's positioned box). */
export function DrawerProvider({children}: {children: ReactNode}) {
  const [content, setContent] = useState<DrawerContent | null>(null);
  const close = useCallback(() => setContent(null), []);
  const open = useCallback((next: DrawerContent) => setContent((cur) => (cur && next.id && cur.id === next.id ? null : next)), []);
  const api = useMemo(() => ({open, close, openId: content?.id || null}), [open, close, content]);
  return (
    <DrawerContext.Provider value={api}>
      {children}
      <Drawer content={content} onClose={close} />
    </DrawerContext.Provider>
  );
}

export default Drawer;
