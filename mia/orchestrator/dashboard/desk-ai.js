"use strict";
// Desk AI assistant (9 Oct 2026): AIAD-written help inside the desk v2 case file. Three things, all advisory:
//  1. Auto explain: when the user opens a case file, or a new idea / alert row appears, the desk asks AIAD once for a
//     short "why it fired, what to check, data quality" (GET /api/orchestrator/desk/ai/explain). One request at a time,
//     cached per row subject, held back while a CRITICAL banner / entry alarm is on screen, and paused while AIAD is
//     unavailable ("AI assistant unavailable: <reason>", never a blank). One answer that fails the evidence check marks
//     only that row ("AI answer withheld ..."), is not retried and does not pause the other rows (T-515).
//  2. Ask the AI: a question about the open row (focus) and today's session (POST /api/orchestrator/desk/ai/ask).
//  3. Debrief my day: after the close, one click (GET /api/orchestrator/desk/ai/debrief).
// Every AI block carries the "AI" chip (desk-format.js aiChip: "AI-written — please verify."). The AI never approves,
// sizes or executes a trade: AIAD's guard and the server's second guard withhold such text, and this file checks again.
// No sound, no decision write, no order. The panel sits between the case head and body at a FIXED height, so text that
// arrives later never moves the case file (layout shift 0).
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else if (root) { root.MIA_DESK_AI_LIB = api; api.boot(root); }
})(typeof window !== 'undefined' ? window : null, function () {
  const API = '/api/orchestrator/desk/ai';
  const RETRY_UNAVAILABLE_MS = 120000;   // after AIAD said unavailable, wait this long before the next automatic ask
  const CRITICAL_RETRY_MS = 15000;       // a CRITICAL moment holds the queue; look again after this
  const QUEUE_MAX = 6;
  const PRIME_MS = 30000;               // rows that arrive in the first 30 s after load are not 'new'
  const TIMEOUT_MS = 180000;             // exceeds the server's 150 s AIAD wait + 15 s transport timeout
  // Same second guard as the server (desk_ai_router.py): approve / sizing / execution wording is never shown.
  const GUARD = [
    /\b(approv(e|es|ing)|reject (it|this|the idea))\b/i,
    /\b(position[- ]siz\w*|siz(e|ing) (the|your|this|a) (position|trade)|how many (lots|shares|units)|(take|trade|use|add) \d+ lots?|lots? to (take|trade))\b/i,
    /\b(place (an? |the )?order|execute (it|this|the trade))\b/i,
  ];
  const guardHit = text => GUARD.some(rx => rx.test(String(text || '')));
  // T-515 (re-review E-01): AIAD answered, but THIS answer failed its evidence check (e.g. "generation unavailable: use
  // only figures from the evidence; these are not in it: 2026"). That is not "AIAD down": with greedy decoding the same
  // evidence fails the same way, so the row is marked once (never retried automatically, never the raw validator text)
  // and the queue moves on to the other rows at once. Infrastructure wording after the same prefix (no provider answered,
  // no model fits, unreachable, timeout) stays "unavailable" with the 2-minute pause.
  const WITHHELD_VALIDATION = 'AI answer withheld (it did not pass the evidence check); the facts above are computed, not AI.';
  const INFRA = /no configured provider|provider .*not enabled|LOCAL_ONLY|no (local )?model|not fit|vram|memory|gpu|unreachable|not reachable|timeout|timed out|still working|offline|connection|ollama|discover|busy|not configured|HTTP \d/i;
  function answerFailedCheck(body) {
    if (body.validation && typeof body.validation === 'object' && body.validation.passed === false) return true;
    const texts = [body.reason, body.detail, ...(Array.isArray(body.warnings) ? body.warnings : [])]
      .filter(t => typeof t === 'string' && t.trim());
    return texts.some(t => /^\s*generation unavailable:/i.test(t)) && !texts.some(t => INFRA.test(t));
  }

  // The AI subject of a desk row: an MIA idea (by id) or an Orchestrator decision; null = nothing to explain.
  function subjectOf(row) {
    if (!row || typeof row !== 'object') return null;
    const mode = row.test ? 'replay' : 'live';
    const src = row.src || {};
    const ideaId = row.ideaId || src.payload?.idea_id || src.idea_id || null;
    if (ideaId) return {key: `idea:${mode}:${ideaId}`, idea_id: String(ideaId), mode};
    const decisionId = src.payload?.decision_id || src.decision_id || null;
    if (decisionId) return {key: `decision:${decisionId}`, decision_id: String(decisionId), mode};
    return null;
  }
  // Rows whose arrival is worth an automatic explanation: new ideas to decide and index alerts.
  const isAlertRow = row => Boolean(row) && (row.kind === 'idea' || row.kind === 'watch' || row.kind === 'approaching');

  function istMinutes(now) {
    const d = new Date(now + 330 * 60000);
    return d.getUTCHours() * 60 + d.getUTCMinutes();
  }
  const afterClose = now => istMinutes(now) >= 15 * 60 + 30;
  // 9 Oct 2026 (user, INOXWIND pick): watch-only rows (picks, observed signals, paper ideas, plan, index watch) have no MIA
  // idea or decision for the explain route. The panel stays open on them and explains the row from its OWN figures
  // (desk-format.js plainWatchRow: computed, never labelled AI), and a question typed below carries the row's figures.
  const WATCH_KINDS = ['pick', 'observed', 'approaching', 'plan', 'watch'];
  const KIND_NOUN = {pick: 'pick', observed: 'observed signal', approaching: 'paper idea', plan: 'plan', watch: 'index watch'};
  function rowExplain(row, fmt) {
    if (!row || !WATCH_KINDS.includes(row.kind) || !fmt || typeof fmt.plainWatchRow !== 'function') return null;
    let p = null;
    try { p = fmt.plainWatchRow(row); } catch { p = null; }
    const why = (Array.isArray(row.src?.why) ? row.src.why : []).filter(w => typeof w === 'string' && w.trim()).slice(0, 3);
    const noun = KIND_NOUN[row.kind] || 'row';
    return {text: p ? p.sentence : '', why, noun, note: `AI explains ideas and decisions; ask about this ${noun} below.`,
      focus: `${String(row.name || row.symbol || noun).slice(0, 60)} (${noun}): ${p ? p.sentence : ''}`.slice(0, 260)};
  }

  /**
   * The queue / cache / availability core, without the DOM. env: fetchJson(url, init) -> Promise<body>, now(),
   * isCritical(), setTimer(fn, ms), onChange().
   */
  function createCore(env) {
    const now = env.now || (() => Date.now());
    const results = new Map();   // subject key -> {status: 'queued'|'loading'|'ok'|'unavailable'|'withheld', text, reason, provider, at}; 'withheld' is final for the subject (T-515)
    const queue = [];            // subjects, highest priority first
    const seenRows = new Set();
    let primedAt = null, busy = false, timer = null;
    const state = {unavailableUntil: 0, unavailableReason: null, requests: 0};
    const changed = () => { try { env.onChange && env.onChange(); } catch { /* render only */ } };
    const schedule = ms => { if (timer) return; timer = env.setTimer(() => { timer = null; pump(); }, ms); };

    function normalise(body) {
      if (!body || typeof body !== 'object') return {status: 'unavailable', reason: 'empty response'};
      if (!body.available && answerFailedCheck(body)) return {status: 'withheld', validation: true, reason: WITHHELD_VALIDATION};
      if (body.available && typeof body.text === 'string' && body.text.trim()) {
        if (guardHit(body.text)) return {status: 'withheld', reason: 'AI text withheld: it mentioned approving, sizing or placing a trade. You decide; the AI only explains.'};
        return {status: 'ok', text: body.text.trim(), provider: body.provider || 'AIAD', dataQuality: body.data_quality || null, cached: Boolean(body.cached), at: now()};
      }
      if (body.withheld) return {status: 'withheld', reason: body.reason || 'AI text withheld by the wording guard'};
      return {status: 'unavailable', reason: body.reason || body.detail || 'no answer'};
    }
    const busyReason = r => /^busy/i.test(String(r || ''));

    function request(subject, opts = {}) {
      if (!subject || !subject.key) return false;
      const have = results.get(subject.key);
      if (have && (have.status === 'ok' || have.status === 'withheld' || have.status === 'loading')) return false;   // once per subject
      if (queue.some(s => s.key === subject.key)) {
        if (opts.front) { const i = queue.findIndex(s => s.key === subject.key); queue.unshift(queue.splice(i, 1)[0]); pump(); }
        return false;
      }
      if (opts.front) queue.unshift(subject); else queue.push(subject);
      while (queue.length > QUEUE_MAX) { const dropped = queue.pop(); if (results.get(dropped.key)?.status === 'queued') results.delete(dropped.key); }
      results.set(subject.key, {status: 'queued'});
      changed();
      pump();
      return true;
    }

    async function pump() {
      if (busy || !queue.length) return;
      if (now() < state.unavailableUntil) { schedule(state.unavailableUntil - now()); return; }
      if (env.isCritical && env.isCritical()) { schedule(CRITICAL_RETRY_MS); return; }
      const subject = queue.shift();
      busy = true;
      results.set(subject.key, {status: 'loading'});
      changed();
      const q = subject.idea_id ? `idea_id=${encodeURIComponent(subject.idea_id)}` : `decision_id=${encodeURIComponent(subject.decision_id)}`;
      let out;
      try {
        state.requests += 1;
        out = normalise(await env.fetchJson(`${API}/explain?${q}&mode=${encodeURIComponent(subject.mode || 'live')}`));
      } catch (e) {
        out = {status: 'unavailable', reason: (e && e.message) || 'request failed'};
      }
      busy = false;
      if (out.status === 'unavailable') {
        if (busyReason(out.reason)) { queue.unshift(subject); results.set(subject.key, {status: 'queued'}); schedule(5000); changed(); return; }
        // not cached: the subject waits at the front and is asked again after RETRY_UNAVAILABLE_MS (one probe, not a loop)
        state.unavailableUntil = now() + RETRY_UNAVAILABLE_MS; state.unavailableReason = out.reason;
        queue.unshift(subject); results.set(subject.key, {status: 'queued'}); schedule(RETRY_UNAVAILABLE_MS);
        changed(); return;
      } else {
        if (out.status === 'ok') { state.unavailableUntil = 0; state.unavailableReason = null; }
        results.set(subject.key, out);
      }
      changed();
      if (queue.length) pump();
    }

    // Rows on the desk: everything seen during the first PRIME_MS after the first rows arrive is only recorded (the desk's
    // sources answer at different times; no burst on load); after that, a NEW alert / idea row is explained once.
    function observeRows(rows) {
      const list = Array.from(rows || []);
      if (list.length && primedAt === null) primedAt = now();
      const priming = primedAt === null || now() - primedAt < PRIME_MS;
      for (const row of list) {
        if (seenRows.has(row.key)) continue;
        seenRows.add(row.key);
        if (!priming && isAlertRow(row)) request(subjectOf(row));
      }
    }
    function opened(row) { const s = subjectOf(row); if (s) request(s, {front: true}); return s; }

    async function ask(question, subject, focus) {
      const q = String(question || '').trim();
      if (q.length < 3) return {status: 'unavailable', reason: 'type a question first (3 characters or more)'};
      // a watch-only row has no id for the server: the question carries the row's own figures (evidence only)
      const body = {question: (focus && !subject ? `About ${focus} Question: ${q}` : q).slice(0, 500), mode: subject?.mode || 'live'};
      if (subject?.idea_id) body.idea_id = subject.idea_id; else if (subject?.decision_id) body.decision_id = subject.decision_id;
      try {
        state.requests += 1;
        return normalise(await env.fetchJson(`${API}/ask`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}));
      } catch (e) { return {status: 'unavailable', reason: (e && e.message) || 'request failed'}; }
    }
    async function debrief() {
      try { state.requests += 1; return normalise(await env.fetchJson(`${API}/debrief`)); }
      catch (e) { return {status: 'unavailable', reason: (e && e.message) || 'request failed'}; }
    }
    const unavailable = () => (now() < state.unavailableUntil ? state.unavailableReason : null);
    return {request, opened, observeRows, ask, debrief, result: key => results.get(key) || null, unavailable, state, queue, pump};
  }

  const CSS = `
.dai { flex: none; border-bottom: 1px solid var(--dv-line, #2b3340); background: var(--dv-s2, #1b212a); padding: 6px 12px; font-size: 13px; color: var(--dv-tx, #cdd5df); }
.dai-top { display: flex; align-items: center; gap: 8px; min-height: 24px; }
.dai-p { margin: 2px 0 4px; line-height: 18px; } .dai-h { font-weight: 600; } .dai-list { margin: 0 0 4px; padding-left: 18px; line-height: 18px; }
.dai-text strong { font-weight: 600; color: var(--dv-tx, #e6edf3); }
.dai-top b { font-size: 12px; font-weight: 600; letter-spacing: .05em; color: var(--dv-dim, #8f99a8); text-transform: uppercase; }
.dai-top .dai-sp { flex: 1; }
/* rehearsal 9 Oct: about 8 lines of the answer show (was 118 px, about 3 lines); still a FIXED height, so no layout shift */
.dai-out { height: 11.2em; overflow: auto; margin-top: 4px; line-height: 1.4; white-space: pre-wrap; overflow-wrap: anywhere; }
.dai.is-min .dai-out, .dai.is-min .dai-ask { display: none; }
.dv-side > .dai { border: 1px solid var(--dv-line, #2b3340); border-radius: 8px; margin-bottom: 10px; }
.dai.is-empty .dai-out { height: auto; max-height: 11.2em; }
.dai-note { color: var(--dv-dim, #8f99a8); font-size: 12px; }
.dai-unavail { color: var(--dv-act, #f2b544); }
.dai-ask { display: flex; gap: 6px; margin-top: 6px; }
.dai-ask input { flex: 1; min-width: 0; background: var(--dv-s1, #151a21); color: var(--dv-tx, #cdd5df); border: 1px solid var(--dv-line, #2b3340); border-radius: 6px; padding: 4px 8px; font: inherit; }
.dai button { background: var(--dv-s3, #232a35); color: var(--dv-tx, #cdd5df); border: 1px solid var(--dv-line, #2b3340); border-radius: 6px; padding: 2px 10px; font: inherit; font-size: 12.5px; cursor: pointer; min-height: 26px; }
.dai button:disabled { opacity: .55; cursor: default; }
.dai-block + .dai-block { margin-top: 6px; padding-top: 6px; border-top: 1px dashed var(--dv-line, #2b3340); }
.dai-q { color: var(--dv-mu, #a9b2bf); font-style: italic; }
.dai .ai-chip { color: var(--dv-info, #9aa9bd); }
/* 9 Oct 2026 (user: the description area took the whole width on a full page): the answer and the question box stop at
   ~75 characters; the panel keeps its fixed height (no layout shift). */
.dai-out, .dai-ask { max-width: 78ch; }
.dai-out { font-size: 13.5px; line-height: 20px; }`;

  // The AI routes' reader (both Desks): a non-2xx answer is {available: false, reason}; a hung request ends after TIMEOUT_MS
  async function aiFetchJson(url, init) {
    const ctl = typeof AbortController === 'function' ? new AbortController() : null;
    const t = ctl ? setTimeout(() => ctl.abort(), TIMEOUT_MS) : null;
    try {
      const r = await fetch(url, {cache: 'no-store', headers: {Accept: 'application/json'}, ...(init || {}), ...(ctl ? {signal: ctl.signal} : {})});
      let body = null; try { body = await r.json(); } catch { /* not JSON */ }
      if (!r.ok) return {available: false, reason: (body && (body.reason || body.detail)) || `HTTP ${r.status}`};
      return body;
    } catch (e) {
      throw new Error(e && e.name === 'AbortError' ? 'AIAD took too long; try again' : 'Orchestrator not reachable');
    } finally { if (t) clearTimeout(t); }
  }

  function boot(win) {
    const doc = win.document;
    if (!doc || win.MIA_DESK_AI) return;
    const fetchJson = aiFetchJson;
    // a sound-critical MOMENT: the urgent banner is flashing (a fresh CRITICAL event, alerts-fx.js) or the entry alarm is
    // ringing (trade-alarm.js). A held, already-seen CRITICAL line does not stop the assistant for the rest of the day.
    const isCritical = () => Boolean(doc.querySelector('#fx-banner.fx-flash:not([hidden]), .alarm-active'));
    let render = () => {};
    let minimised = true;   // set from the stored preference when the panel is built
    const core = createCore({fetchJson, isCritical, now: () => Date.now(), setTimer: (fn, ms) => setTimeout(fn, ms), onChange: () => render()});
    const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const chip = () => (win.MIA_FMT && win.MIA_FMT.aiChip ? win.MIA_FMT.aiChip(doc) : (() => { const c = el('span', 'ai-chip', 'AI'); c.title = 'AI-written — please verify.'; return c; })());

    // the panel (one node, re-attached after every case-file rebuild)
    const panel = el('section', 'dai'); panel.id = 'desk-ai'; panel.setAttribute('aria-label', 'AI assistant');
    const top = el('div', 'dai-top');
    const title = el('b', null, 'AI assistant');
    const status = el('span', 'dai-note');
    const debriefBtn = el('button', null, 'Debrief my day'); debriefBtn.type = 'button'; debriefBtn.hidden = true;
    debriefBtn.title = 'After the close: an AI-written summary of today\'s ideas, decisions and your own trades (Trade Tracker). Please verify.';
    const minBtn = el('button', null, 'Hide'); minBtn.type = 'button';
    top.append(title, status, el('span', 'dai-sp'), debriefBtn, minBtn);
    const out = el('div', 'dai-out'); out.setAttribute('aria-live', 'polite');
    const form = el('form', 'dai-ask');
    const input = el('input'); input.type = 'text'; input.maxLength = 500; input.placeholder = 'Ask about this row or today';   // T-531 D12: fits the input at 1366 (was cut mid-word)
    input.title = 'Ask the AI about this row or today (e.g. which risk checks applied?)';
    input.setAttribute('aria-label', 'Ask the AI');
    const askBtn = el('button', null, 'Ask'); askBtn.type = 'submit';
    form.append(input, askBtn);
    panel.append(top, out, form);
    // T-886 step 10 (spec 2.1, 3): one line by default (title + a short status); Show opens the answer and the question
    // box. A browser where the user opened it ('0' stored) keeps it open.
    try { minimised = win.localStorage.getItem('mia.desk.ai.min') !== '0'; } catch { /* preference only */ }
    const applyMin = () => { panel.classList.toggle('is-min', minimised); minBtn.textContent = minimised ? 'Show' : 'Hide'; render(); };
    applyMin();
    minBtn.addEventListener('click', () => { minimised = !minimised; try { win.localStorage.setItem('mia.desk.ai.min', minimised ? '1' : '0'); } catch { /* preference only */ } applyMin(); });

    let current = null;          // subject of the open case file
    let currentRowKey = null;    // the desk row key of the open case file
    let currentRow = null;       // the desk row itself (watch-only rows are explained from their own figures)
    const extras = [];           // ask / debrief answers for the open subject: {q, res}
    let extrasKey = null;

    // T-1512: the model's text as simple, safe markdown (paragraphs, bold, lists) through the shared parser
    // (/ui-core/fact-format.js markdownBlocks, as MIA_FACTS). Every piece is a text node: no HTML from the model is
    // rendered. Without the parser the text stays one plain line with the markdown markers removed.
    function aiText(text) {
      const X = win.MIA_FACTS;
      if (!X || typeof X.markdownBlocks !== 'function') return [doc.createTextNode(String(text).replace(/\*\*|__|^#+\s*/gm, ''))];
      const parts = ps => ps.map(x => (x.bold ? el('strong', null, x.text) : doc.createTextNode(x.text)));
      return X.markdownBlocks(text).map(bk => {
        if (bk.type === 'ul' || bk.type === 'ol') { const list = el(bk.type, 'dai-list'); bk.items.forEach(it => { const li = el('li'); li.append(...parts(it)); list.appendChild(li); }); return list; }
        const n = el('p', bk.type === 'h' ? 'dai-p dai-h' : 'dai-p'); n.append(...parts(bk.parts)); return n;
      });
    }
    function block(res, label) {
      const b = el('div', 'dai-block');
      if (label) b.appendChild(el('div', 'dai-q', label));
      if (!res || res.status === 'queued') { b.appendChild(el('span', 'dai-note', 'AI explanation queued (one request at a time; held during a critical alert).')); return b; }
      if (res.status === 'loading') { b.appendChild(el('span', 'dai-note', 'Asking the AI assistant…')); return b; }
      if (res.status === 'unavailable') { b.appendChild(el('span', 'dai-unavail', `AI assistant unavailable: ${res.reason}`)); return b; }
      if (res.status === 'withheld') { b.appendChild(el('span', 'dai-unavail', res.reason)); return b; }
      const p = el('div', 'dai-text'); p.append(chip(), ...aiText(res.text)); b.appendChild(p);
      // user 8 Oct: the model name is not printed (the chip says AI); where it ran stays visible, the full label is the tooltip
      const where = String(res.provider || 'AIAD').replace(/^.*?\bvia\b/i, 'via');
      const meta = [`AI-written ${where}`]; if (res.dataQuality) meta.push(`data quality (computed): ${res.dataQuality}`);
      const m = el('div', 'dai-note', meta.join(' · ')); m.title = String(res.provider || ''); b.appendChild(m);
      return b;
    }

    render = function () {
      const res = current ? core.result(current.key) : null;
      const down = core.unavailable();
      const nodes = [];
      const own = current ? null : rowExplain(currentRow, win.MIA_FMT);
      panel.classList.toggle('is-empty', !current && !own);   // nothing to explain: one compact line, no reserved height
      if (own) {
        const b = el('div', 'dai-block dai-own'); b.dataset.testid = 'ai-own';
        b.appendChild(el('div', 'dai-q', `This ${own.noun}, from its own figures (computed, not AI):`));
        if (own.text) b.appendChild(el('div', null, own.text));
        if (own.why.length) b.appendChild(el('div', 'dai-note', `Why it is listed: ${own.why.join('; ')}.`));
        b.appendChild(el('div', 'dai-note', own.note));
        nodes.push(b);
      } else if (!current) {   // T-886 spec 3: short lines; the full sentence is the tooltip
        const n = el('span', 'dai-note', currentRowKey ? 'AI: no idea to explain · Ask ▸' : 'AI ▸ Explain · Ask');
        n.title = currentRowKey ? 'This row has no MIA idea or decision behind it: nothing for the AI to explain. You can still ask about today below.' : 'Open a row: the AI explains why it fired, what to check and the data quality. Or ask about today below.';
        nodes.push(n);
      }
      else if (down && (!res || res.status === 'queued')) nodes.push(block({status: 'unavailable', reason: `${down} (asked again automatically in about 2 minutes)`}));
      else nodes.push(block(res));
      extras.forEach(x => nodes.push(block(x.res, x.q)));
      out.replaceChildren(...nodes);
      // T-886: the one-line (minimised) panel says where it stands in a few words
      status.textContent = !minimised ? (down ? 'unavailable' : '') : down ? 'unavailable'
        : own ? 'computed figures · Show ▸' : !current ? (currentRowKey ? 'no idea to explain · Ask ▸' : 'Explain · Ask ▸')
        : ({queued: 'queued', loading: 'asking…', ok: 'explanation ready ▸', withheld: 'withheld', unavailable: 'unavailable'}[res?.status || 'queued'] || 'ready ▸');
      debriefBtn.hidden = !afterClose(Date.now());
    };

    form.addEventListener('submit', async ev => {
      ev.preventDefault();
      const q = input.value.trim(); if (!q) return;
      const entry = {q: `You asked: ${q}`, res: {status: 'loading'}};
      extras.push(entry); extrasKey = current?.key || null; askBtn.disabled = true; render();
      entry.res = await core.ask(q, current, current ? null : rowExplain(currentRow, win.MIA_FMT)?.focus);
      askBtn.disabled = false; input.value = ''; render();
    });
    debriefBtn.addEventListener('click', async () => {
      const entry = {q: 'Debrief of today (AI-written; your trades from the Trade Tracker)', res: {status: 'loading'}};
      extras.push(entry); debriefBtn.disabled = true; render();
      entry.res = await core.debrief();
      debriefBtn.disabled = false; render();
    });

    function attach(caseCol) {
      // user 9 Oct: the assistant sits in the case file's side column, not between the header and the trade details
      const side = caseCol.querySelector(':scope > .dv-casebody > .dv-side');
      if (side) { if (panel.parentNode !== side || side.firstChild !== panel) side.prepend(panel); return; }
      if (panel.parentNode === caseCol) return;
      const head = caseCol.querySelector(':scope > .dv-casehead');
      // T-1648: no case file yet ("Loading desk…" / "Select a row"): under what is drawn, never over the tools line (prepended,
      // it pushed the tools line and the empty note 39 px down on load)
      if (head) head.after(panel); else caseCol.append(panel);
    }
    function tick() {
      const desk = win.MIA_DESK_V2;
      if (!desk || typeof desk.model !== 'function') return;
      const m = desk.model();
      if (m && m.byKey) core.observeRows(m.byKey.values());
      const key = (desk.state && desk.state.selected) || null;
      if (key === currentRowKey) return;   // same case file (a row that left the list keeps its explanation)
      const row = key && m && m.byKey ? m.byKey.get(key) : null;
      currentRowKey = key;
      currentRow = row || null;
      current = row ? core.opened(row) : null;   // opening a case file asks once (cached per subject)
      if ((current && current.key) !== extrasKey) { extras.length = 0; extrasKey = current ? current.key : null; }
      render();
    }
    function start() {
      const caseCol = doc.querySelector('#desk-v2 .dv-case');
      if (!caseCol) return false;
      const style = el('style'); style.id = 'desk-ai-css'; style.textContent = CSS; doc.head.appendChild(style);
      attach(caseCol);
      // the case file is rebuilt with replaceChildren: put the panel back in the same task (before paint, no shift)
      new win.MutationObserver(() => { attach(caseCol); tick(); }).observe(caseCol, {childList: true});   // a new case file: explain it now, not on the next 2 s tick
      render(); tick();
      setInterval(tick, 2000);
      return true;
    }
    win.MIA_DESK_AI = {core, render: () => render(), tick: () => tick(), subjectOf};
    if (!win.MIA_DESK_V2_ON) return;   // the old layout: nothing to attach to
    let tries = 0;
    const wait = () => { if (start()) return; if (++tries < 60) setTimeout(wait, 500); };
    wait();
  }

  return {createCore, subjectOf, rowExplain, isAlertRow, guardHit, answerFailedCheck, afterClose, aiFetchJson, boot, API, WITHHELD_VALIDATION};
});
