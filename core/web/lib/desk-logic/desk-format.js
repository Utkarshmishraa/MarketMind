"use strict";
// T-389.3: shared formatting helpers of the Orchestrator desk. Moved out of ideas-view.js WITHOUT behaviour change so the
// current layout (ideas-view.js) and the new desk (desk-model.js / desk-v2.js, T-389) use the same words and numbers.
// Pure functions only (one exception: copyPlainText, with an injectable window/document): no fetch, no storage. Loaded before ideas-view.js (window.MIA_FMT); node tests require()
// it directly. Decision support only: nothing here sizes, approves or orders anything.
(function () {
  // T-1724: num, dateOf, price and the test-mode gate live in fmt-core.js (the alert rules and the test-mode hook load
  // only that file); read here, never copied, and re-exported below.
  const {TEST_TITLE, TEST_LABEL, testGate} = require('./fmt-core.js');
  // T-2288: the helpers the Desk list's row model (desk-rows.js) needs live in desk-format-core.js (the Charts list loads
  // only that file); read here, never copied, and re-exported below.
  const {num, dateOf, price, istClock, words, istDay, todayIst, stampAt, tsOf, kiteName, kiteExpiry,
    LIFECYCLE_RE, queueKind, itemTimeIso, lotOf, gateVerdict, gateValue, approveBlockReason, ageLabel, coarseDuration, staleAge,
    leftText, tradeSide, sideLabel, reviewLines, btTooFew} = require('./desk-format-core.js');
  const {sentenceMoney} = require('../ui-core/money.js');   // T-2507: the shared rupee format (whole rupees, true minus)
  // T-389 performance: the formatters are built once (Intl objects are costly to create). Same locales and options as
  // the toLocale*String calls they replace, so the output is identical (ECMA-402: toLocaleString = Intl.*Format.format).
  const DT_IST = new Intl.DateTimeFormat('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  // T-2080: a session day ("2026-10-26") as "Mon 26 Oct" (no comma, whatever the browser); a calendar date, so read in UTC
  const DT_WDAY = new Intl.DateTimeFormat('en-GB', {timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short'});
  const sessionDay = iso => {
    const d = new Date(`${iso}T00:00:00Z`);
    if (!Number.isFinite(d.getTime())) return String(iso || 'an unknown day');
    const part = Object.fromEntries(DT_WDAY.formatToParts(d).map(x => [x.type, x.value]));
    return `${part.weekday} ${part.day} ${part.month}`;
  };
  const ist = iso => { const date = dateOf(iso); return date ? DT_IST.format(date) : '—'; };
  const stamp = iso => stampAt(iso);
  // T-386 follow-up (CURRENT_STATE 7 Oct "the Kite symbol copy can still paste garbled text"): the clipboard gets
  // exactly the plain Kite tradingsymbol. Same rules as the server's lib/personal-trades.js kiteSymbol(): NFKC (full-width
  // letters), invisible / formatting characters removed (zero-width, BOM, soft hyphen, bidi marks and isolates), edge
  // and non-breaking spaces trimmed, upper case, an exchange prefix ("NFO:") dropped. Anything that is still not a
  // symbol gives '' (never a guessed symbol).
  const INVISIBLE = /[­؜᠎​-‏‪-‮⁠-⁤⁦-⁩﻿]/g;
  const EDGE_SPACE = /^[\s   　]+|[\s   　]+$/g;
  const COPY_LABEL = Object.freeze({idle: 'Copy', done: 'Copied', failed: 'Copy failed - select and copy'});   // plain ASCII
  /**
   * Copy plain text; done(true) when it reached the clipboard, done(false) when the caller must offer manual selection.
   * navigator.clipboard exists only on secure pages (HTTPS, localhost); the plain-HTTP LAN page uses an off-screen
   * textarea + execCommand('copy') inside the same click (user gesture). The only DOM helper in this file: the window
   * and document are injectable so node tests can drive it.
   */
  function copyPlainText(text, done, env = {}) {
    const win = env.win !== undefined ? env.win : (typeof window !== 'undefined' ? window : undefined);
    const doc = env.doc !== undefined ? env.doc : (typeof document !== 'undefined' ? document : undefined);
    const value = String(text ?? '');
    const finish = ok => { try { done(Boolean(ok)); } catch { /* label update only */ } };
    if (!value) { finish(false); return; }
    const legacy = () => {
      if (!doc || typeof doc.createElement !== 'function' || typeof doc.execCommand !== 'function' || !doc.body) return false;
      const area = doc.createElement('textarea');
      area.value = value;
      area.setAttribute('readonly', '');
      area.setAttribute('aria-hidden', 'true');
      // Off-screen but rendered (display:none would copy nothing); 16px so iOS does not zoom.
      area.style.cssText = 'position:fixed;top:0;left:-9999px;width:1px;height:1px;padding:0;border:0;opacity:0;font-size:16px;';
      const active = doc.activeElement;
      doc.body.appendChild(area);
      let ok = false;
      try {
        if (typeof area.focus === 'function') area.focus();
        area.select();
        if (typeof area.setSelectionRange === 'function') area.setSelectionRange(0, value.length);
        ok = Boolean(doc.execCommand('copy'));
      } catch { ok = false; }
      finally {
        doc.body.removeChild(area);
        if (active && typeof active.focus === 'function') { try { active.focus(); } catch { /* ignore */ } }
      }
      return ok;
    };
    const api = win && win.isSecureContext && win.navigator && win.navigator.clipboard;
    if (!api || typeof api.writeText !== 'function') { finish(legacy()); return; }
    try { api.writeText(value).then(() => finish(true), () => finish(legacy())); } catch { finish(legacy()); }
  }
  const lotsText = v => (num(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: 1}) : '—');
  // T-1724: the test-mode gate (TEST_TITLE, TEST_LABEL, testGate) is fmt-core.js's, re-exported below.

  // ── 9 Oct 2026 clarity pass (user: "numbers floating everywhere; the user is an inexperienced trader"). Pure helpers
  // that turn figures the case file already shows into ONE plain sentence, a few labelled key figures and a price
  // ladder. Nothing new is computed beyond simple differences of shown prices; unknown stays UNKNOWN, never zero.
  // Wording: facts only, never "approve", "size" or "order" advice. T-882 / T-924: no personal budget unit exists, so R is
  // only ever the trade's own multiple, written "trade R".
  const UNK = 'UNKNOWN';
  const rs = v => (num(v) ? `₹${price(v)}` : `a price ${UNK}`);
  const toneOf = v => (!num(v) || v === 0 ? '' : v > 0 ? 'up' : 'down');
  /** Price ladder, highest first; each rung says what it means for the whole position in ₹ from the entry (gross). */
  function priceLadder(points, {entry, qty, side, paise} = {}) {
    const sign = side === 'SELL' ? -1 : 1;
    const q = num(qty) ? Math.abs(qty) : null;
    const rungs = points.filter(p => p && num(p.price));
    if (rungs.length < 3) return null;
    rungs.sort((a, b) => b.price - a.price);
    return rungs.map(p => {
      const rupees = p.kind !== 'entry' && num(entry) && q != null ? sign * (p.price - entry) * q : null;
      const fine = v => `${v > 0 ? '+' : v < 0 ? '−' : ''}₹${price(Math.abs(v))}`;   // per-share rungs keep the paise
      return {...p, value: price(p.price), rupees: rupees == null ? '' : paise ? fine(rupees) : sentenceMoney(rupees, {sign: true}), tone: toneOf(rupees)};
    });
  }



  // T-1473: the ONE plain-words map shared with the web (core/web/lib/ui-core/plain-words.js, an ES module the page hands
  // over as globalThis.MIA_PLAIN). Read when text is rendered; without it (a page that does not load it) text passes unchanged.
  const plainText = s => { const P = globalThis.MIA_PLAIN; return P && typeof s === 'string' ? P.plainText(s) : s; };
  const MIA_FMT = Object.freeze({plainText, tradeSide, sideLabel, priceLadder, testGate, TEST_LABEL, TEST_TITLE, num, price, ist, istClock, words, istDay, sessionDay, todayIst, stamp, stampAt, tsOf, kiteName, kiteExpiry,
    LIFECYCLE_RE, queueKind, itemTimeIso, lotOf, gateVerdict, gateValue, btTooFew,
    approveBlockReason, lotsText, ageLabel, coarseDuration, staleAge, leftText, COPY_LABEL, copyPlainText, reviewLines});
  module.exports = MIA_FMT;
})();
