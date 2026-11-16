// T-1405 slice c: the smallest DOM React's client renderer needs, so a Vitest test can re-render a tree and count renders
// (React Profiler, memo bail-outs) without a DOM library (none is installed: no jsdom / testing-library). Nodes keep
// children, attributes and text; events, layout and CSS are inert. Test support only; never shipped.
// A style keeps CSS custom properties too: React writes a '--name' style through style.setProperty, as a browser does.
const miniStyle = () => Object.defineProperties({}, {
  setProperty: {value(name, value) { this[name] = value; }, writable: true, configurable: true},
  removeProperty: {value(name) { delete this[name]; }, writable: true, configurable: true},
  getPropertyValue: {value(name) { return this[name] ?? ''; }, writable: true, configurable: true},
});
class Node {
  constructor(type, name, doc) {
    this.nodeType = type; this.nodeName = name; this.tagName = name; this.ownerDocument = doc;
    this.childNodes = []; this.parentNode = null; this.attributes = {}; this.style = miniStyle(); this.namespaceURI = 'http://www.w3.org/1999/xhtml';
  }
  get firstChild() { return this.childNodes[0] || null; }
  get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
  /** the nearest ancestor-or-self with a '#id' selector's id (the only form the app's pages ask for); else null */
  closest(sel) {
    const id = /^#([\w-]+)$/.exec(String(sel))?.[1];
    for (let n = this; n && id; n = n.parentNode) if (n.attributes?.id === id) return n;
    return null;
  }
  get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
  get nextSibling() { const s = this.parentNode?.childNodes; return s ? s[s.indexOf(this) + 1] || null : null; }
  appendChild(n) { n.parentNode?.removeChild(n); this.childNodes.push(n); n.parentNode = this; return n; }
  insertBefore(n, ref) {
    if (!ref) return this.appendChild(n);
    n.parentNode?.removeChild(n); this.childNodes.splice(this.childNodes.indexOf(ref), 0, n); n.parentNode = this; return n;
  }
  removeChild(n) { this.childNodes.splice(this.childNodes.indexOf(n), 1); n.parentNode = null; return n; }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
  removeAttribute(k) { delete this.attributes[k]; }
  hasAttribute(k) { return k in this.attributes; }
  addEventListener() {}
  removeEventListener() {}
  focus() {}
  get textContent() { return this.nodeType === 3 ? this.nodeValue : this.childNodes.map((c) => c.textContent).join(''); }
  set textContent(v) { this.childNodes = []; if (v) this.appendChild(this.ownerDocument.createTextNode(String(v))); }
  /** the first descendant matching '[attr]' or '[attr="value"]' (the forms the pages ask for); else null */
  querySelector(sel) {
    const m = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(String(sel));
    const find = (n) => {
      for (const c of n.childNodes) {
        if (c.nodeType === 1 && m && c.hasAttribute(m[1]) && (m[2] === undefined || c.getAttribute(m[1]) === m[2])) return c;
        const hit = find(c);
        if (hit) return hit;
      }
      return null;
    };
    return find(this);
  }
  querySelectorAll(sel) {
    const m = /^\[([\w-]+)\]$/.exec(sel);
    const out = [];
    const walk = (n) => { if (n.nodeType === 1 && m && n.hasAttribute(m[1])) out.push(n); n.childNodes.forEach(walk); };
    walk(this);
    return out;
  }
}

export function installMiniDom() {
  const doc = new Node(9, '#document', null);
  doc.ownerDocument = doc;
  doc.createElement = (tag) => new Node(1, String(tag).toUpperCase(), doc);
  doc.createElementNS = (_ns, tag) => doc.createElement(tag);
  doc.createTextNode = (text) => { const t = new Node(3, '#text', doc); t.nodeValue = String(text); return t; };
  doc.createComment = (text) => { const c = new Node(8, '#comment', doc); c.nodeValue = String(text); return c; };
  doc.documentElement = doc.appendChild(doc.createElement('html'));
  doc.body = doc.documentElement.appendChild(doc.createElement('body'));
  doc.activeElement = doc.body;
  const win = globalThis;
  win.window = win; win.document = doc;
  win.HTMLElement = Node; win.HTMLIFrameElement = class {};
  win.navigator = win.navigator || {userAgent: 'node'};
  win.getComputedStyle = () => ({getPropertyValue: () => ''});
  win.matchMedia = () => ({matches: false, addEventListener() {}, removeEventListener() {}});
  win.addEventListener = win.addEventListener || (() => {});
  win.removeEventListener = win.removeEventListener || (() => {});
  return doc;
}
