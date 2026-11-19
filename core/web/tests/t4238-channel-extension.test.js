// T-4238 (owner 19 Nov 2026): the Chrome extension's DOM reader (tools/channel-extension/reader.js) on SAVED SYNTHETIC page fixtures
// (tests/fixtures/t4238-channel-page-k.html and -a.html: invented names, ids and texts; no real post). A small stand-in DOM (a tiny HTML
// reader and the few selector forms the reader uses) runs the very code the extension runs. Behaviour only: which messages are read, what
// is NEW, what is history, the channel match, the self-test that says "selectors need updating", and that the extension can only look.
import { describe, expect, it } from 'vitest';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const R = require('../../../tools/channel-extension/reader.js');
const EXT = fileURLToPath(new URL('../../../tools/channel-extension/', import.meta.url));
const fixture = (name) => readFileSync(new URL(`./fixtures/${name}`, import.meta.url), 'utf8');

// ---- a tiny DOM: tags, attributes, text, descendant + compound selectors (tag .class [attr] [attr="v"]) ----
const VOID = new Set(['img', 'br', 'input', 'meta', 'link', 'hr']);
function parse(html) {
  const root = { tag: '#root', attrs: {}, children: [], parent: null };
  let node = root;
  const re = /<!--[\s\S]*?-->|<\/([a-z0-9]+)\s*>|<([a-z0-9]+)((?:\s+[a-z-]+(?:="[^"]*")?)*)\s*\/?>|([^<]+)/gi;
  let m;
  while ((m = re.exec(html))) {
    if (m[0].startsWith('<!--')) continue;
    if (m[1]) { let n = node; while (n && n.tag !== m[1].toLowerCase()) n = n.parent; if (n && n.parent) node = n.parent; continue; }
    if (m[2]) {
      const attrs = {};
      for (const a of m[3].matchAll(/([a-z-]+)(?:="([^"]*)")?/gi)) attrs[a[1]] = a[2] ?? '';
      const el = { tag: m[2].toLowerCase(), attrs, children: [], parent: node };
      node.children.push(el);
      if (!VOID.has(el.tag) && !m[0].endsWith('/>')) node = el;
      continue;
    }
    node.children.push({ text: m[4], parent: node });
  }
  return decorate(root);
}
function matches(el, simple) {
  const m = [...simple.matchAll(/^([a-z0-9]+)|\.([\w-]+)|\[([\w-]+)(?:="([^"]*)")?\]/gi)];
  return m.every(([, tag, cls, attr, value]) => (tag ? el.tag === tag : cls ? (el.attrs.class || '').split(/\s+/).includes(cls)
    : value === undefined ? attr in el.attrs : el.attrs[attr] === value));
}
function descendants(el) { return el.children.flatMap((c) => (c.tag ? [c, ...descendants(c)] : [])); }
function decorate(el) {
  el.querySelectorAll = (sel) => {
    const parts = sel.trim().split(/\s+/);
    let scope = [el];
    for (const part of parts) scope = [...new Set(scope.flatMap((s) => descendants(s).filter((d) => matches(d, part))))];
    return scope;
  };
  el.querySelector = (sel) => el.querySelectorAll(sel)[0] || null;
  el.getAttribute = (name) => (name in el.attrs ? el.attrs[name] : null);
  Object.defineProperty(el, 'textContent', { get: () => el.children.map((c) => (c.tag ? c.textContent : c.text)).join('') });
  el.children.forEach((c) => c.tag && decorate(c));
  return el;
}

describe('T-4238 the reader on a /k page', () => {
  const doc = parse(fixture('t4238-channel-page-k.html'));

  it('finds the client, the chat title and the channel match (a part of the name, any case); another chat does not match', () => {
    expect(R.detectClient(doc)).toBe('k');
    const title = R.chatTitle(doc, 'k');
    expect(title).toBe('Synthetic Option Alerts');
    expect(R.titleMatches(title, 'option alerts')).toBe(true);
    expect(R.titleMatches(title, '  SYNTHETIC  option ')).toBe(true);
    expect(R.titleMatches(title, 'Some other group')).toBe(false);
    expect(R.titleMatches(title, '')).toBe(false);                                   // no setting: nothing matches
  });

  it('reads each message: id, time from the page, text without its trailing time, reply id, https image link only', () => {
    const posts = R.readAll(doc, 'k');
    expect(posts.map((p) => p.post_id)).toEqual(['101', '102', '103', '104']);
    expect(posts[0]).toMatchObject({ text: 'WATCHLIST NIFTY 23200 CE 25 NOV', reply_to: null, has_image: false, image_url: null });
    expect(posts[0].at).toBe(new Date(1763525400 * 1000).toISOString());
    expect(posts[1].text).toBe('BUY NIFTY 23200 CE 25 NOV @ 184\nTarget: 205 / 220\nStop Loss: 160');   // line breaks kept, the 09:36 dropped
    expect(posts[1]).toMatchObject({ has_image: true, image_url: 'https://example.invalid/photo-102.jpg' });
    expect(posts[2]).toMatchObject({ reply_to: '102', text: 'Target 1 achieved at 208.8, book partial profit' });
    expect(posts[3]).toMatchObject({ at: null, has_image: true, image_url: null });                  // a blob: link is no link; no time on the page
  });

  it('sends only messages above the baseline taken when the chat was opened: history and repeats never', () => {
    const posts = R.readAll(doc, 'k');
    const baseline = R.highestId(posts);
    expect(baseline).toBe(104);
    expect(R.newPosts(posts, baseline, new Set())).toEqual([]);                       // everything on the page at the start is old
    const more = [...posts, { post_id: '105', id_number: 105 }, { post_id: '99', id_number: 99 }, { post_id: '106', id_number: 106 }];
    expect(R.newPosts(more, baseline, new Set()).map((p) => p.post_id)).toEqual(['105', '106']);       // 99 is history scrolled in
    expect(R.newPosts(more, baseline, new Set(['105'])).map((p) => p.post_id)).toEqual(['106']);        // de-duplicated by message id
    expect(R.newPosts([{ post_id: 'x', id_number: null }], 0, new Set())).toEqual([]);                  // an id that is not a number is not sent
  });

  it('passes the self-test, and says what is wrong when the page changed', () => {
    expect(R.selfTest(doc)).toEqual({ ok: true, client: 'k', problems: [] });
    const renamed = parse(fixture('t4238-channel-page-k.html').replaceAll('bubble', 'msg').replaceAll('peer-title', 'chat-name'));
    const bad = R.selfTest(renamed);
    expect(bad.ok).toBe(false);
    expect(bad.problems[0]).toMatch(/no chat title and message elements/);
    const noText = parse('<div class="chat-info"><span class="peer-title">X</span></div><div class="bubbles-inner"><div class="bubble" data-mid="7"></div></div>');
    expect(R.selfTest(noText)).toMatchObject({ ok: false, problems: ['no message has text or an image'] });
    const noIds = parse('<div class="chat-info"><span class="peer-title">X</span></div><div class="bubbles-inner"><div class="bubble" data-mid="abc"><div class="message">hi</div></div></div>');
    expect(R.selfTest(noIds).problems).toEqual(['no message id is a number']);
  });
});

describe('T-4238 the reader on an /a page', () => {
  const doc = parse(fixture('t4238-channel-page-a.html'));

  it('uses the /a selectors; a message with no timestamp has no time (the extension then uses the moment it first saw it)', () => {
    expect(R.detectClient(doc)).toBe('a');
    expect(R.chatTitle(doc, 'a')).toBe('Synthetic Option Alerts');
    const posts = R.readAll(doc, 'a');
    expect(posts.map((p) => [p.post_id, p.at, p.text])).toEqual([
      ['55', null, 'BUY ACMEBANK 1500 PE NOV @ 24.8 Targets 29 / 34 SL 18'], ['56', null, 'ACMEBANK 1500 PE exit alert']]);
    expect(R.selfTest(doc).ok).toBe(true);
  });
});

describe('T-4238 the extension can only look', () => {
  const read = (name) => readFileSync(`${EXT}${name}`, 'utf8');
  const code = (name) => read(name).replace(/\/\/.*$/gm, '');

  it('has no click, typing, scrolling, form or event-sending call in the page scripts', () => {
    for (const name of ['reader.js', 'content.js', 'pair.js']) {
      for (const bad of ['.click(', '.submit(', 'dispatchEvent', 'scrollIntoView', 'scrollTo(', '.focus(', 'execCommand', 'contenteditable', 'XMLHttpRequest', 'fetch(', 'WebSocket', 'sendBeacon', '.value =']) {
        expect(code(name), `${name} ${bad}`).not.toContain(bad);
      }
    }
  });

  it('talks only to the MarketMind app (two paths, a Bearer token), never to Telegram', () => {
    const bg = code('background.js');
    expect(bg.match(/\/api\/[a-z/-]+/g).sort()).toEqual(['/api/ideas/channel/ingest', '/api/ideas/channel/window', '/api/ideas/channel/window']);
    expect(bg).toContain('Authorization: `Bearer ${token}`');
    expect(bg).not.toMatch(/telegram\.org\/(?!\*)|api\.telegram/);
    expect(bg).toContain("credentials: 'omit'");
  });

  it('is a Manifest V3 extension with no build step, the Telegram page as its only page, and storage as its only permission', () => {
    const m = JSON.parse(read('manifest.json'));
    expect(m.manifest_version).toBe(3);
    expect(m.permissions).toEqual(['storage']);
    expect(m.content_scripts).toHaveLength(2);
    expect(m.content_scripts[0].matches).toEqual(['https://web.telegram.org/*']);          // /a and /k are both under it
    expect(m.content_scripts[0].js).toEqual(['reader.js', 'content.js']);
    expect(m.content_scripts[1].js).toEqual(['pair.js']);                                  // the app's own System page only
    expect(m.content_scripts[1].matches.every((x) => /\/system\*$/.test(x))).toBe(true);
    expect(m.host_permissions).toContain('https://web.telegram.org/*');
    expect(m.background.service_worker).toBe('background.js');
    expect(m.options_ui.page).toBe('options.html');
    for (const name of ['manifest.json', 'content.js', 'background.js', 'options.html', 'options.js', 'reader.js', 'pair.js']) expect(read(name).length, name).toBeGreaterThan(100);
  });

  it('keeps every selector in the one SELECTORS object of reader.js', () => {
    expect(Object.keys(R.SELECTORS).sort()).toEqual(['a', 'k']);
    for (const cfg of Object.values(R.SELECTORS)) for (const key of ['title', 'messages', 'id', 'time', 'text', 'textDrop', 'replyTo', 'image']) expect(cfg, key).toHaveProperty(key);
    const content = code('content.js');
    expect(content).not.toMatch(/querySelector(All)?\((?!R\.SELECTORS)['"`]/);           // no selector string of its own
  });
});

// ---- T-4238 (owner 19 Nov 2026): a group with topics, a sticky date header, service lines, a caption, a reply quote, an edit, the scroll ----
describe('T-4238 the reader on a group topic page', () => {
  const html = fixture('t4238-channel-page-topic.html');
  const doc = parse(html);

  it('matches the channel on the group name OR the topic name shown in the header', () => {
    expect(R.detectClient(doc)).toBe('k');
    expect(R.chatTitles(doc, 'k')).toEqual(['Synthetic Trading Group', 'Option Alerts Topic']);
    expect(R.titleMatches(R.chatTitles(doc, 'k'), 'option alerts')).toBe(true);           // the topic
    expect(R.titleMatches(R.chatTitles(doc, 'k'), 'trading group')).toBe(true);           // the group
    expect(R.titleMatches(R.chatTitles(doc, 'k'), 'another group')).toBe(false);
    expect(R.titleMatches('Synthetic Option Alerts', 'alerts')).toBe(true);               // a single title still works
  });

  it('never reads the sticky date header, a date pill or a service line as a post', () => {
    const posts = R.readAll(doc, 'k');
    expect(posts.map((p) => p.post_id)).toEqual(['910', '911']);
  });

  it('takes the caption of an image as its text, without the edited mark or the time', () => {
    const [first] = R.readAll(doc, 'k');
    expect(first).toMatchObject({ has_image: true, image_url: 'https://example.invalid/photo-910.jpg', text: 'BUY NIFTY 23200 CE 25 NOV @ 184 Target 205 SL 160' });
  });

  it('keeps the replied-to id of a quote and leaves the quoted text out of the message', () => {
    const [, reply] = R.readAll(doc, 'k');
    expect(reply).toMatchObject({ reply_to: '910', text: 'Target 1 achieved at 205' });
    expect(reply.text).not.toMatch(/quoted/);
  });

  it('notices an edited message by its id: only a message already sent, with changed non-empty text', () => {
    const before = R.readAll(doc, 'k');
    const sent = new Map(before.map((p) => [p.post_id, p.text]));
    expect(R.editedPosts(before, sent)).toEqual([]);
    const after = R.readAll(parse(html.replace('Target 205 SL 160', 'Target 210 SL 165')), 'k');
    expect(R.editedPosts(after, sent).map((p) => [p.post_id, p.text])).toEqual([['910', 'BUY NIFTY 23200 CE 25 NOV @ 184 Target 210 SL 165']]);
    expect(R.editedPosts(after, new Map())).toEqual([]);                                  // a message we never sent is not an edit
    expect(R.editedPosts([{ post_id: '910', text: '' }], sent)).toEqual([]);              // not rendered yet is not a change
  });

  it('treats ids below the baseline, which the load-older scroll renders, as history', () => {
    const posts = R.readAll(doc, 'k');
    const baseline = R.highestId(posts);
    const older = [{ post_id: '800', id_number: 800, text: 'old' }, ...posts, { post_id: '912', id_number: 912, text: 'new' }];
    expect(R.newPosts(older, baseline, new Set()).map((p) => p.post_id)).toEqual(['912']);
  });

  it('passes the self-test', () => {
    expect(R.selfTest(doc)).toEqual({ ok: true, client: 'k', problems: [] });
  });
});

describe('T-4238 pairing from the app\'s own System page', () => {
  const P = require('../../../tools/channel-extension/pair.js');
  const TOKEN = 'a'.repeat(64);
  const win = { location: { origin: 'http://127.0.0.1:4000' } };
  win.postMessage = (message, origin) => { win.sent.push([message, origin]); };
  const event = (over = {}) => ({ source: win, origin: win.location.origin, data: { type: P.REQUEST, token: TOKEN, app: win.location.origin }, ...over });
  const storage = () => { const kept = []; return { kept, set: (value, done) => { kept.push(value); done(); } }; };

  it('stores the token and the app address and answers the page, only for the page itself', () => {
    win.sent = [];
    const st = storage();
    expect(P.handle(event(), win, st)).toBe(true);
    expect(st.kept).toEqual([{ token: TOKEN, baseUrl: 'http://127.0.0.1:4000' }]);
    expect(win.sent).toEqual([[{ type: P.ANSWER }, 'http://127.0.0.1:4000']]);
  });

  it('ignores a message from another window or origin, another type, a bad token and a different app address', () => {
    win.sent = [];
    const st = storage();
    for (const bad of [event({ source: {} }), event({ origin: 'https://evil.example' }), event({ data: { type: 'other', token: TOKEN, app: win.location.origin } }),
      event({ data: { type: P.REQUEST, token: 'short', app: win.location.origin } }), event({ data: { type: P.REQUEST, token: TOKEN, app: 'https://evil.example' } }),
      event({ data: null }), null]) {
      expect(P.handle(bad, win, st)).toBe(false);
    }
    expect(st.kept).toEqual([]);
    expect(win.sent).toEqual([]);
  });

  it('is the same message the System card posts (one shape in both places)', () => {
    const model = require('node:fs').readFileSync(`${EXT}../../core/web/components/system/channel-pair-model.js`, 'utf8');
    expect(model).toContain(`'${P.REQUEST}'`);
    expect(model).toContain(`'${P.ANSWER}'`);
  });
});
