"use strict";
// Desk AI assistant (9 Oct 2026): AIAD-written help inside the desk v2 case file. Three things, all advisory:
//  1. Auto explain: when the user opens a case file, or a new idea / alert row appears, the desk asks AIAD once for a
//     short "why it fired, what to check, data quality" (GET /api/ideas/desk/ai/explain). One request at a time,
//     cached per row subject, held back while a CRITICAL banner / entry alarm is on screen, and paused while AIAD is
//     unavailable ("AI assistant unavailable: <reason>", never a blank). One answer that fails the evidence check marks
//     only that row ("AI answer withheld ..."), is not retried and does not pause the other rows (T-515).
//  2. Ask the AI: a question about the open row (focus) and today's session (POST /api/ideas/desk/ai/ask).
//  3. Debrief my day: after the close, one click (GET /api/ideas/desk/ai/debrief).
// Every AI block carries the "AI" chip (desk-format.js aiChip: "AI-written — please verify."). The AI never approves,
// sizes or executes a trade: AIAD's guard and the server's second guard withhold such text, and this file checks again.
// No sound, no decision write, no order. The panel sits between the case head and body at a FIXED height, so text that
// arrives later never moves the case file (layout shift 0).
(function (factory) {
  const api = factory();
  module.exports = api;
})(function () {
  const API = '/api/ideas/desk/ai';
  const RETRY_UNAVAILABLE_MS = 120000;   // after AIAD said unavailable, wait this long before the next automatic ask
  const CRITICAL_RETRY_MS = 15000;       // a CRITICAL moment holds the queue; look again after this
  const QUEUE_MAX = 6;
  // T-1790: the server answers 'pending' while the model writes in the background; the desk asks again after the server's
  // retry_after_s (bounded), at most PENDING_POLLS_MAX times per subject, then says the AI is still writing.
  const PENDING_RETRY_MS = [1000, 30000];
  const PENDING_POLLS_MAX = 36;
  // T-1790: the server keys its cache by the idea's evidence fingerprint, so a card that changed is explained again. A
  // row opened again after REFRESH_MS asks once more QUIETLY: the answer on screen stays until a new one arrives (an
  // unchanged card is the server's cached answer at once; a changed one is 'pending', then the new text).
  const REFRESH_MS = 60000;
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

  // T-2143 (owner 29 Oct: "RAG is not visible"): the knowledge-library documents AIAD sent with the question (title,
  // date, source; desk_ai_router `sources`), listed under the answer so the reader sees what the AI read besides MIA's
  // evidence. The list is added after the wording guard ran on the AI's own text; titles are data, shown as text.
  const SOURCE_WORDS = {news: 'news', market_news: 'news', market_event: 'market event', research: 'research note', note: 'note'};
  // R11-31: the one IST date (lib/ist-format.js, also behind desk-format.js) with its year: "4 Nov 2026"
  const {istDate, istDateKey} = require('../ist-format.js');
  const dayWithYear = at => `${istDate(at)} ${String(istDateKey(at)).slice(0, 4)}`;
  function librarySources(list) {
    return (Array.isArray(list) ? list : []).filter(s => s && typeof s.title === 'string' && s.title.trim()).slice(0, 5).map(s => {
      const at = Date.parse(s.published_at);
      return {title: s.title.trim().replace(/\s+/g, ' ').slice(0, 160), date: Number.isFinite(at) ? dayWithYear(at) : 'date not recorded',
        kind: SOURCE_WORDS[s.source_type] || String(s.source_type || 'document').replace(/_/g, ' '), outlet: s.source_name || null};
    });
  }
  function withSources(text, sources) {
    if (!sources.length) return text;
    const lines = sources.map(s => `- ${s.title} · ${s.date} · ${s.kind}${s.outlet ? ` (${s.outlet})` : ''}`);
    return `${text}\n\n**Sources the AI read from the knowledge library:**\n${lines.join('\n')}`;
  }

  // The AI subject of a desk row: an MIA idea (by id) or an Orchestrator decision; null = nothing to explain.
  function subjectOf(row) {
    if (!row || typeof row !== 'object' || row.test) return null;   // T-1851: TEST rows are never explained (no TEST store)
    const mode = 'live';
    const src = row.src || {};
    const ideaId = row.ideaId || src.payload?.idea_id || src.idea_id || null;
    if (ideaId) return {key: `idea:${mode}:${ideaId}`, idea_id: String(ideaId), mode};
    const decisionId = src.payload?.decision_id || src.decision_id || null;
    if (decisionId) return {key: `decision:${decisionId}`, decision_id: String(decisionId), mode};
    return null;
  }
  // Rows whose arrival is worth an automatic explanation: new ideas to decide and index alerts.
  const isAlertRow = row => Boolean(row) && (row.kind === 'idea' || row.kind === 'watch' || row.kind === 'approaching');

  // 9 Oct 2026 (user, INOXWIND pick): watch-only rows (picks, observed signals, paper ideas, plan, index watch) have no MIA
  // idea or decision for the explain route. The panel stays open on them and explains the row from its OWN figures
  // (desk-format.js plainWatchRow: computed, never labelled AI), and a question typed below carries the row's figures.
  const WATCH_KINDS = ['pick', 'observed', 'approaching', 'watch'];
  const KIND_NOUN = {pick: 'pick', observed: 'observed signal', approaching: 'paper idea', watch: 'index watch'};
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
    const state = {unavailableUntil: 0, unavailableReason: null, aiOff: false, requests: 0};
    const changed = () => { try { env.onChange && env.onChange(); } catch { /* render only */ } };
    const schedule = ms => { if (timer) return; timer = env.setTimer(() => { timer = null; pump(); }, ms); };

    function normalise(body) {
      if (!body || typeof body !== 'object') return {status: 'unavailable', reason: 'empty response'};
      if (body.pending) {
        const ms = Math.round(Number(body.retry_after_s) * 1000);
        return {status: 'pending', retryMs: Math.min(PENDING_RETRY_MS[1], Math.max(PENDING_RETRY_MS[0], Number.isFinite(ms) ? ms : 0))};
      }
      if (!body.available && answerFailedCheck(body)) return {status: 'withheld', validation: true, reason: WITHHELD_VALIDATION};
      if (body.available && typeof body.text === 'string' && body.text.trim()) {
        if (guardHit(body.text)) return {status: 'withheld', reason: 'AI text withheld: it mentioned approving, sizing or placing a trade. You decide; the AI only explains.'};
        const sources = librarySources(body.sources);
        return {status: 'ok', text: withSources(body.text.trim(), sources), sources, provider: body.provider || 'local AI', dataQuality: body.data_quality || null, cached: Boolean(body.cached), at: now(),
          // T-2816: the option prices the answer was written from (the server's quote_basis), read against the card's own
          quoteBasis: body.quote_basis && typeof body.quote_basis === 'object' ? body.quote_basis : null};
      }
      if (body.withheld) return {status: 'withheld', reason: body.reason || 'AI text withheld by the wording guard'};
      return {status: 'unavailable', reason: body.reason || body.detail || 'no answer', off: body.ai_off === true};   // T-1195: AI stopped
    }

    function request(subject, opts = {}) {
      if (!subject || !subject.key) return false;
      const have = results.get(subject.key);
      if (opts.refresh && have && have.status === 'ok' && !have.refreshing && now() - (have.at || 0) >= REFRESH_MS
          && !queue.some(s => s.key === subject.key)) {
        queue.unshift({...subject, quiet: true, polls: 0, notBefore: 0});
        results.set(subject.key, {...have, refreshing: true});
        pump();
        return true;
      }
      if (have && (have.status === 'ok' || have.status === 'withheld' || have.status === 'loading')) return false;   // once per subject
      if (queue.some(s => s.key === subject.key)) {
        if (opts.front) { const i = queue.findIndex(s => s.key === subject.key); queue.unshift(queue.splice(i, 1)[0]); pump(); }
        return false;
      }
      if (opts.front) queue.unshift(subject); else queue.push(subject);
      while (queue.length > QUEUE_MAX) { const dropped = queue.pop(); const r = results.get(dropped.key); if (r?.status === 'queued' || r?.pending) results.delete(dropped.key); }
      results.set(subject.key, {status: 'queued'});
      changed();
      pump();
      return true;
    }

    async function pump() {
      if (busy || !queue.length) return;
      if (now() < state.unavailableUntil) { schedule(state.unavailableUntil - now()); return; }
      if (env.isCritical && env.isCritical()) { schedule(CRITICAL_RETRY_MS); return; }
      const at = queue.findIndex(s => !(s.notBefore > now()));   // a pending subject waits for its own retry time
      if (at < 0) { schedule(Math.min(...queue.map(s => s.notBefore)) - now()); return; }
      const subject = queue.splice(at, 1)[0];
      busy = true;
      const shown = subject.quiet ? results.get(subject.key) : null;   // a quiet refresh keeps the answer on screen
      if (!shown) results.set(subject.key, {status: 'loading'});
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
      if (shown && (out.status === 'unavailable' || (out.status === 'pending' && (subject.polls || 0) + 1 >= PENDING_POLLS_MAX))) {
        results.set(subject.key, {...shown, refreshing: false});   // the refresh failed: the old answer stays, no pause
        changed();
        if (queue.length) pump();
        return;
      }
      if (out.status === 'pending') {
        subject.polls = (subject.polls || 0) + 1;
        if (subject.polls >= PENDING_POLLS_MAX) {
          results.set(subject.key, {status: 'unavailable', reason: 'the AI is still writing this explanation; open the row again later'});
        } else {
          subject.notBefore = now() + out.retryMs;
          queue.push(subject);                      // the other rows are asked meanwhile
          results.set(subject.key, shown || {status: 'loading', pending: true});
          schedule(out.retryMs);
        }
        changed();
        if (queue.some(s => !(s.notBefore > now()))) pump();
        return;
      }
      if (out.status === 'unavailable') {
        // not cached: the subject waits at the front and is asked again after RETRY_UNAVAILABLE_MS (one probe, not a loop)
        state.unavailableUntil = now() + RETRY_UNAVAILABLE_MS; state.unavailableReason = out.reason; state.aiOff = Boolean(out.off);
        queue.unshift(subject); results.set(subject.key, {status: 'queued'}); schedule(RETRY_UNAVAILABLE_MS);
        changed(); return;
      } else {
        if (out.status === 'ok') { state.unavailableUntil = 0; state.unavailableReason = null; state.aiOff = false; }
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
    function opened(row) { const s = subjectOf(row); if (s) request(s, {front: true, refresh: true}); return s; }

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
    const aiOff = () => Boolean(unavailable()) && state.aiOff;   // T-1195: the plain 'AI is off' state, not an error
    return {request, opened, observeRows, ask, debrief, result: key => results.get(key) || null, unavailable, aiOff, state, queue, pump};
  }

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
      throw new Error(e && e.name === 'AbortError' ? 'The AI took too long; try again' : 'ideas service not reachable');
    } finally { if (t) clearTimeout(t); }
  }

  // T-2507 (design 8.2 Desk): the AI note's card face is its first sentence (markdown marks dropped); the drawer shows all
  function briefText(text) {
    const plain = String(text || '').replace(/^\s*(?:[-*]|\d+\.|#+)\s+/gm, '').replace(/[*_`>]/g, '').replace(/\s+/g, ' ').trim();
    const m = /^(.+?[.!?])(?:\s|$)/.exec(plain);
    return m ? m[1] : plain;
  }

  // T-2816 (live 2 Nov, MAZDOCK 1760 CE: the explanation said "last price 40.95" while the card showed 49.8; the server's
  // check passes at answer time and a cached answer is re-checked only when read again): the card's option prices now
  // (the row's item.liquidity, else item.quote_display: the same quote the card reads), and premiumMoved = the first
  // price the answer STATES from its quote_basis that the card no longer shows ({key, then, now}), else null. The note
  // then withholds that text and asks again (AiNote). A figure the answer does not state is never compared.
  const FIGURE = /(?<![\d.])\d+(?:\.\d+)?(?![\d.])/g;
  const isPrice = v => typeof v === 'number' && Number.isFinite(v) && v > 0;
  function cardPrices(row) {
    const item = row && row.src && typeof row.src === 'object' ? row.src : {};
    const q = [item.liquidity, item.quote_display].find(x => x && typeof x === 'object' && ['bid', 'ask', 'ltp'].some(k => isPrice(x[k])));
    return q ? Object.fromEntries(['bid', 'ask', 'ltp'].filter(k => isPrice(q[k])).map(k => [k, q[k]])) : {};
  }
  function premiumMoved(res, row) {
    const then = res && res.status === 'ok' && res.quoteBasis && res.quoteBasis.prices && typeof res.quoteBasis.prices === 'object' ? res.quoteBasis.prices : null;
    if (!then) return null;
    const stated = (String(res.text || '').match(FIGURE) || []).map(Number);
    const current = cardPrices(row);
    for (const [key, value] of Object.entries(then)) {
      if (!isPrice(value) || !stated.some(f => Math.abs(f - value) < 0.005)) continue;
      if (isPrice(current[key]) && Math.abs(current[key] - value) >= 0.005) return {key, then: value, now: current[key]};
    }
    return null;
  }
  return {REFRESH_MS, createCore, subjectOf, rowExplain, cardPrices, premiumMoved, isAlertRow, guardHit, answerFailedCheck, aiFetchJson, librarySources, withSources, briefText, API, WITHHELD_VALIDATION};
});
