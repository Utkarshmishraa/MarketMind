// MarketMind channel reader (T-4238). Pure DOM reading, no network, no clicks, no scrolling: it only LOOKS at what the page has rendered.
// All selectors of web.telegram.org live in ONE object (SELECTORS) with a self-test: when Telegram changes its page the
// extension says "selectors need updating" and sends nothing, instead of sending garbage.
//
// What it copes with: a channel, or a group with topics (the chat is matched on the group name OR the topic name shown in the header);
// the sticky date header and service messages (no message id, or marked, so never read as a post); an image with a caption (the caption
// is the text); a reply quote (its message id is kept, its quoted text is not part of the message); a message the channel edited (read again
// by its id: the changed text is reported); and the load-older-messages scroll (older ids are history, never sent; the page is never
// scrolled by this code).
//
// It works on any object with querySelector / querySelectorAll / getAttribute / textContent (a real Document, or the test's small
// stand-in over a saved synthetic HTML fixture). Classic script: loaded by the manifest before content.js, and require()d by the unit
// test (module.exports at the bottom).
(function (root) {
  'use strict';

  // The two web clients: /k (WebK) and /a (WebA). Each entry lists CANDIDATE selectors, tried in order, so one renamed class
  // does not break the reader. Every value is a plain CSS selector or an attribute name. EDIT HERE when the self-test fails.
  const SELECTORS = {
    k: {
      title: ['.chat-info .peer-title', '.topbar .peer-title'],
      topic: ['.chat-info .topic-title', '.chat-info .topic-name', '.sticky-header .topic-title'],   // a group's open topic
      messages: ['.bubbles-inner .bubble[data-mid]', '.bubble[data-mid]'],
      skipClasses: ['service', 'is-date', 'is-group-first-hidden'],     // service lines and date pills carry an id but are not posts
      id: { attr: 'data-mid' },
      time: { attr: 'data-timestamp', unit: 's' },          // unix seconds; absent -> the time the message was first seen
      text: ['.message', '.bubble-content .message', '.caption', '.bubble-content .text'],   // an image's caption is its text
      textDrop: ['.time', '.edited', '.reactions', '.reply', '.attachment', '.forward'],   // children whose text is not the message
      replyTo: [{ sel: '.reply[data-mid]', attr: 'data-mid' }, { sel: '.reply[data-reply-to-mid]', attr: 'data-reply-to-mid' },
        { sel: '[data-reply-to-mid]', attr: 'data-reply-to-mid' }],
      image: ['.attachment img', '.media-photo'],
    },
    a: {
      title: ['.MiddleHeader .ChatInfo .fullName', '.MiddleHeader .info .title'],
      topic: ['.MiddleHeader .topic-title', '.MiddleHeader .ChatInfo .topic'],
      messages: ['.Message[data-message-id]', '[data-message-id]'],
      skipClasses: ['ActionMessage', 'message-date-group', 'service-message'],
      id: { attr: 'data-message-id' },
      time: { attr: 'data-timestamp', unit: 's' },
      text: ['.text-content', '.content-inner .text-content', '.caption'],
      textDrop: ['.MessageMeta', '.reactions', '.EmbeddedMessage', '.forward-title'],
      replyTo: [{ sel: '.EmbeddedMessage[data-message-id]', attr: 'data-message-id' }, { sel: '[data-reply-to]', attr: 'data-reply-to' },
        { sel: '[data-reply-to-message-id]', attr: 'data-reply-to-message-id' }],
      image: ['.media-inner img', '.Photo img'],
    },
  };

  const first = (scope, list) => {
    for (const sel of list) {
      const hit = scope.querySelector(sel);
      if (hit) return hit;
    }
    return null;
  };
  const all = (scope, list) => {
    for (const sel of list) {
      const hits = Array.from(scope.querySelectorAll(sel));
      if (hits.length) return hits;
    }
    return [];
  };
  const clean = (text) => String(text || '').replace(/\s+/g, ' ').trim();

  /** Which web client's selectors fit this page: the first whose chat title AND message elements are both present. */
  function detectClient(doc, selectors = SELECTORS) {
    for (const [name, cfg] of Object.entries(selectors)) {
      if (first(doc, cfg.title) && all(doc, cfg.messages).length) return name;
    }
    return null;
  }

  /** Every title the header shows: the chat's and, in a group with topics, the open topic's ([] when no selector finds one). */
  function chatTitles(doc, client, selectors = SELECTORS) {
    if (!client) return [];
    const cfg = selectors[client];
    const out = [];
    for (const list of [cfg.title, cfg.topic || []]) {
      for (const sel of list) for (const el of Array.from(doc.querySelectorAll(sel))) {
        const text = clean(el.textContent);
        if (text && !out.includes(text)) out.push(text);
      }
    }
    return out;
  }

  /** The open chat's title, as the page shows it ('' when no selector finds it). */
  function chatTitle(doc, client, selectors = SELECTORS) {
    const el = client ? first(doc, selectors[client].title) : null;
    return el ? clean(el.textContent) : '';
  }

  /** True when the open chat is the configured one: any shown title (the group's or the topic's) contains the setting, any case,
   *  whitespace folded. ``titles`` is one title or a list. */
  function titleMatches(titles, wanted) {
    const w = clean(wanted).toLowerCase();
    return Boolean(w) && [].concat(titles || []).some((t) => clean(t).toLowerCase().includes(w));
  }

  function textOf(el, cfg) {
    for (const sel of cfg.text) {
      for (const holder of Array.from(el.querySelectorAll(sel))) {
        const dropped = new Set();
        for (const dsel of cfg.textDrop) for (const d of Array.from(holder.querySelectorAll(dsel))) dropped.add(clean(d.textContent));
        let raw = String(holder.textContent || '');
        for (const d of dropped) {
          const t = raw.replace(/\s+$/, '');
          if (d && t.endsWith(d)) raw = t.slice(0, -d.length);   // a trailing time or counter
        }
        // line breaks are kept (the app's parser reads a post line by line); runs of spaces are folded
        const text = raw.split('\n').map(clean).filter(Boolean).join('\n');
        if (text) return text;
      }
    }
    return '';
  }

  const numeric = (id) => (/^\d+$/.test(String(id)) ? Number(id) : null);
  const skipped = (el, cfg) => {
    const classes = String(el.getAttribute('class') || '').split(/\s+/);
    return (cfg.skipClasses || []).some((c) => classes.includes(c));
  };

  /** One message element as a post: {post_id, at (ISO or null), text, reply_to, has_image, image_url, id_number}; null when it has no id
   *  or is a service line / date pill. */
  function readMessage(el, client, selectors = SELECTORS) {
    const cfg = selectors[client];
    if (skipped(el, cfg)) return null;
    const id = clean(el.getAttribute(cfg.id.attr));
    if (!id) return null;
    let at = null;
    const stamp = cfg.time && el.getAttribute(cfg.time.attr);
    if (stamp && /^\d+$/.test(stamp)) at = new Date(Number(stamp) * (cfg.time.unit === 's' ? 1000 : 1)).toISOString();
    let replyTo = null;
    for (const r of cfg.replyTo) {
      const hit = el.querySelector(r.sel);
      const value = hit && clean(hit.getAttribute(r.attr));
      if (value && value !== id) { replyTo = value; break; }
    }
    const img = first(el, cfg.image);
    const src = img ? String(img.getAttribute('src') || '') : '';
    return { post_id: id, at, text: textOf(el, cfg), reply_to: replyTo, has_image: Boolean(img),
      image_url: /^https:\/\//.test(src) ? src.slice(0, 500) : null, id_number: numeric(id) };   // an image link only when it is a plain https URL; nothing is downloaded
  }

  /** Every message element the page has RENDERED, oldest first, as posts (what is not rendered is never asked for). */
  function readAll(doc, client, selectors = SELECTORS) {
    return all(doc, selectors[client].messages).map((el) => readMessage(el, client, selectors)).filter(Boolean);
  }

  /** The self-test: why the reader cannot be trusted on this page, or [] when the page reads as expected. Run on the channel's page. */
  function selfTest(doc, selectors = SELECTORS) {
    const client = detectClient(doc, selectors);
    if (!client) return { ok: false, client: null, problems: ['no chat title and message elements found by any client\'s selectors'] };
    const problems = [];
    if (!chatTitles(doc, client, selectors).length) problems.push('the chat title is empty');
    const posts = readAll(doc, client, selectors);
    if (!posts.length) problems.push('no message has an id');
    else if (!posts.some((p) => p.id_number !== null)) problems.push('no message id is a number');
    else if (!posts.some((p) => p.text || p.has_image)) problems.push('no message has text or an image');
    return { ok: problems.length === 0, client, problems };
  }

  /** The messages to send: only ids ABOVE the baseline (the highest id on the page when the chat was opened) and not seen before.
   *  History that loads when the owner scrolls up has lower ids and is never sent. */
  function newPosts(posts, baseline, seen) {
    const out = [];
    for (const p of posts) {
      if (p.id_number === null || p.id_number <= baseline || seen.has(p.post_id)) continue;
      out.push(p);
    }
    return out.sort((a, b) => a.id_number - b.id_number);
  }

  /** The messages we already sent whose text has changed on the page (the channel edited them): read again by id. ``sent`` maps an
   *  id to the text last sent; a message that now reads empty (not rendered yet) is not a change. */
  function editedPosts(posts, sent) {
    return posts.filter((p) => sent.has(p.post_id) && p.text && p.text !== sent.get(p.post_id));
  }

  const highestId = (posts) => posts.reduce((m, p) => (p.id_number !== null && p.id_number > m ? p.id_number : m), 0);

  const api = { SELECTORS, detectClient, chatTitle, chatTitles, titleMatches, readMessage, readAll, selfTest, newPosts, editedPosts, highestId };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.MarketMindChannelReader = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
