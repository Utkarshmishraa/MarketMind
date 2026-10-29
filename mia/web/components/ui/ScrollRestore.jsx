'use client';
// T-2141 (owner 29 Oct, the standard dashboard app shell): the one main content container (.content-wrap) is the only
// scroll area, so the browser's own scroll restoration (the document) no longer applies. This keeps each page's scroll
// position for the tab session (sessionStorage, per path and query) and puts it back when the viewer returns to the page:
// as soon as the page is tall enough, and never after the viewer scrolls, clicks or types. A blocked storage only
// loses the position. Renders nothing.
import {useEffect} from 'react';
import {usePathname, useSearchParams} from 'next/navigation';

export const SCROLL_KEY = 'mm-ui-scroll:v1';
const read = () => { try { return JSON.parse(sessionStorage.getItem(SCROLL_KEY) || '{}') || {}; } catch { return {}; } };
const write = (map) => { try { sessionStorage.setItem(SCROLL_KEY, JSON.stringify(map)); } catch { /* position only */ } };

export default function ScrollRestore() {
  const path = usePathname();
  const query = useSearchParams()?.toString() || '';
  const key = `${path}${query ? `?${query}` : ''}`;
  useEffect(() => {
    const box = document.querySelector('.content-wrap');
    if (!box) return undefined;
    const want = Number(read()[key]) || 0;
    let restoring = want > 0;
    const stop = () => { restoring = false; ro?.disconnect(); };
    const tryRestore = () => {
      if (!restoring) return;
      if (box.scrollHeight - box.clientHeight >= want) { box.scrollTop = want; stop(); }
    };
    const ro = typeof ResizeObserver === 'function' && restoring ? new ResizeObserver(tryRestore) : null;
    if (ro) { ro.observe(box); if (box.firstElementChild) ro.observe(box.firstElementChild); }
    tryRestore();
    let raf = 0;
    const save = () => {
      if (raf) return;
      raf = requestAnimationFrame(() => { raf = 0; if (!restoring) write({...read(), [key]: Math.round(box.scrollTop)}); });
    };
    const user = ['wheel', 'touchstart', 'keydown', 'pointerdown'];
    box.addEventListener('scroll', save, {passive: true});
    user.forEach((t) => box.addEventListener(t, stop, {passive: true}));
    return () => {
      cancelAnimationFrame(raf); stop();
      box.removeEventListener('scroll', save);
      user.forEach((t) => box.removeEventListener(t, stop));
    };
  }, [key]);
  return null;
}
