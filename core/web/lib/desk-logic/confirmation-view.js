"use strict";
// T-2642 (owner mandate Part 4.1-4.2: no alert just because one indicator flashes; independent dimensions, no double
// counting): the Desk card's confirmation block in plain words. PURE: it only reads the block the ideas service stored
// with the entry at signal time (payload.detail.confirmation, ideas/ideas/confirmation.py): the entry trigger, ONE
// verdict per indicator group (confirms / contradicts / mixed / no data / stale), the contradictions and the missing or
// stale data. Nothing here judges, re-computes or changes Ready to take; the server's watch reason does that.
(function () {
  const WORDS = {CONFIRMS: 'confirms', CONTRADICTS: 'contradicts', MIXED: 'mixed', NO_DATA: 'no data', STALE: 'stale'};
  const TONE = {CONFIRMS: 'ok', CONTRADICTS: 'crit', MIXED: 'mute', NO_DATA: 'mute', STALE: 'act'};
  const text = v => (typeof v === 'string' ? v : '');
  const list = v => (Array.isArray(v) ? v.filter(x => typeof x === 'string' && x) : []);

  /** The block of one queue item: {summary, trigger, groups [{id, label, verdict, word, tone, text}], contradictions,
   *  missing, stale, watch}, or null when the card carries none (a card stored before the block existed). */
  function confirmationView(item) {
    const pay = item && item.payload && typeof item.payload === 'object' ? item.payload : {};
    const detail = pay.detail && typeof pay.detail === 'object' ? pay.detail : {};
    const b = detail.confirmation;
    if (!b || typeof b !== 'object') return null;
    if (b.unreadable) {
      return {summary: text(b.watch) || 'Confirmation not checked', trigger: '', groups: [], contradictions: [],
        missing: [`the confirmation check (${text(b.unreadable)})`], stale: [], watch: text(b.watch)};
    }
    const groups = Object.entries(b.groups && typeof b.groups === 'object' ? b.groups : {}).map(([id, g]) => {
      const verdict = String((g && g.verdict) || '');
      return {id, label: text(g && g.label) || id, verdict, word: WORDS[verdict] || 'unknown', tone: TONE[verdict] || 'mute',
        text: text(g && g.text)};
    });
    return {
      summary: text(b.summary), trigger: text(b.entry_trigger), groups,
      contradictions: groups.filter(g => g.verdict === 'CONTRADICTS').map(g => `${g.label}: ${g.text}`),
      missing: list(b.missing), stale: list(b.stale), watch: text(b.watch),
    };
  }

  module.exports = {confirmationView, WORDS};
})();
