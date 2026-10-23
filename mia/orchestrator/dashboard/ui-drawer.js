// T-1398 (T-1394 sections 3.5 and 5): the Desk's vanilla twin of mia/web/components/ui/Drawer.tsx. Same element, class
// names, attributes and text (parity: mia/web/tests/e2e/t1394-ui-parity.spec.ts); styles from /ui-core/ui.css. One
// drawer at a time; Esc or "Close · Esc" closes it; focus moves in and back to the opener; Tab stays inside.
// Plain browser ES module (no build step); P1 wires it into the Desk. Also on window.MMUI.

/** Tiny element builder shared by the ui-*.js modules: h('div', {class: 'x', 'data-a': 1}, child, 'text'). */
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'style' && typeof v === 'object') { for (const [p, x] of Object.entries(v)) el.style.setProperty(p.replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`), String(x)); continue; }
    if (k.startsWith('on') && typeof v === 'function') { el.addEventListener(k.slice(2).toLowerCase(), v); continue; }
    el.setAttribute(k === 'className' ? 'class' : k, v === true ? '' : String(v));
  }
  append(el, children);
  return el;
}
export function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === undefined || c === null || c === false || c === '') continue;
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  return el;
}

const FOCUSABLE = 'button, a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

/**
 * The drawer of one page box. `host` is the positioned page element (.ui-page); the aside is appended to it.
 * open({id, title, state, body}) shows it (the same id again closes it, like the web DrawerProvider); close() hides it.
 * title / state / body are strings or nodes.
 */
export function createDrawer(host, doc = document) {
  const aside = h('aside', {class: 'ui-drawer', 'data-open': 'false', 'data-drawer': '', role: 'dialog', 'aria-modal': 'false',
    'aria-hidden': 'true', 'aria-label': 'Details', inert: true});
  host.appendChild(aside);
  let openId = null, opener = null, frame = 0;
  const onKey = (event) => {
    if (event.key === 'Escape') { event.stopPropagation(); api.close(); return; }
    if (event.key !== 'Tab') return;
    const items = [...aside.querySelectorAll(FOCUSABLE)];
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1];
    if (event.shiftKey && doc.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && doc.activeElement === last) { event.preventDefault(); first.focus(); }
  };
  const api = {
    element: aside,
    get openId() { return openId; },
    open(content) {
      if (content && content.id && openId === content.id) { api.close(); return; }
      if (!openId) opener = doc.activeElement;
      openId = (content && content.id) || 'drawer';
      aside.replaceChildren(
        h('div', {class: 'ui-drawer-head'}, h('h2', {class: 'ui-drawer-title'}, content.title), content.state || null,
          h('button', {type: 'button', class: 'ui-btn ui-drawer-close', 'data-drawer-close': true, title: 'Close (Esc)', onClick: () => api.close()}, 'Close · Esc')),
        h('div', {class: 'ui-drawer-body'}, content.body || null));
      aside.setAttribute('data-open', 'true');
      aside.setAttribute('data-drawer', openId);
      aside.removeAttribute('aria-hidden');
      aside.removeAttribute('inert');
      doc.removeEventListener('keydown', onKey);
      doc.addEventListener('keydown', onKey);
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => { const b = aside.querySelector('[data-drawer-close]'); if (b) b.focus(); });
    },
    close() {
      if (!openId) return;
      openId = null;
      cancelAnimationFrame(frame);
      doc.removeEventListener('keydown', onKey);
      aside.replaceChildren();
      aside.setAttribute('data-open', 'false');
      aside.setAttribute('data-drawer', '');
      aside.setAttribute('aria-hidden', 'true');
      aside.setAttribute('inert', '');
      if (opener && typeof opener.focus === 'function' && doc.contains(opener)) opener.focus();
      opener = null;
    },
  };
  return api;
}

if (typeof window !== 'undefined') window.MMUI = Object.assign(window.MMUI || {}, {createDrawer, h});
