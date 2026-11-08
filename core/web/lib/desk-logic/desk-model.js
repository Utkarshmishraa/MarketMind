"use strict";
// T-389.2 / T-1655: the PURE list model of the shared desk rows (desk-rows.js buildDesk without your trades, the list card
// view, the lane order and the facts the Charts list and the Backtest review read). No DOM, no fetch, no storage, no clock
// of its own (the caller passes `now`). T-3266: the old Desk's case file, KPI tiles, glossary chips and focus helpers are
// deleted with it (the Desk is one prepared read, components/desk/DeskView.jsx). Decision support only: nothing here
// approves, sizes for execution, or orders anything.
(function () {
  const F = require('./desk-format.js');
  const {sentenceMoney, signedNumber} = require('../ui-core/money.js');   // T-2507: the shared rupee format (whole rupees, true minus)
  const {num, price, words, istClock} = F;
  // T-1655: the Desk list's row model (buildDesk and everything it uses) lives in desk-rows.js, shared with the Charts list
  const R = require('./desk-rows.js');
  const {SETTINGS, SECTION_OF, sectionOf, FOLDED_BY_DEFAULT, tierOfAlert, RETIRED_ALERT_TYPES, SERVICE_ALERT_KINDS, groupAlerts, premiumFacts, hardToExitLine, levelsOfItem, displayName, phaseOf, expiryFacts, PAST_SL, pastStopBeforeEntry, premiumLine, toEntryText, backtestHoldLine, watchingRows, entryWaitRows, ideaStage, endedCounts, orderLane, OPTION_SYM, FUTURE_SYM, sellMarked, ideaSideOf, INDEX_SPOT_NAMES, INDEX_EXCHANGE, UNDERLYING_ALIAS, indexRoot, newestEntryPerIdea, joinBacktestFamilies, joinSharedFacts, decidedEntriesToday, capFold, floodGroups, closedReview, decisionNote, indexQuoteOf} = R;
  // T-2507 B2 (lead, 31 Oct 2026): the Desk decides on ideas only. Your open trades have one home, Trades
  // (/personal-trades); the shared row model (desk-rows.js) still builds them for the Charts rail and so that an alert on a
  // trade sits on its trade (never on the Desk's "alerts not on a row" line). The Desk's lanes are the rest, in order.
  const OWN_TRADES = 'active';
  const ownTrade = r => Boolean(r && r.lane === OWN_TRADES);
  /** The Desk's model: desk-rows.js buildDesk without your trades (no lane, no row to select). Every CRITICAL alert stays
   *  in `critical` (tab title, focus), whatever row it sits on. */
  function buildDesk(src, opts) {
    const d = R.buildDesk(src, opts);
    const rows = d.rows.filter(r => !ownTrade(r));
    const byKey = new Map([...d.byKey].filter(([, r]) => !ownTrade(r)));
    const flood = d.flood ? {...d.flood, groups: d.flood.groups.map(g => ({...g, firstKey: byKey.has(g.firstKey) ? g.firstKey : null}))} : null;
    return {...d, lanes: d.lanes.filter(l => l.id !== OWN_TRADES), rows, byKey, criticalRows: d.criticalRows.filter(r => !ownTrade(r)), flood};
  }

  function levelText(f) {
    if (!num(f.level)) return `${f.label} —`;
    if (!num(f.points)) return `${f.label} ${price(f.level)}`;
    const rupees = num(f.perLot) ? ` = ${sentenceMoney(f.perLot, {sign: true})}/lot` : ' (lot size unknown)';
    return `${f.label} ${price(f.level)} (${signedNumber(f.points)}${rupees})`;   // T-887: points and rupees only
  }

  // ── T-1359 (owner 22 Oct 2026: "user is not market expert"): the plain-language layer the server puts on each idea card
  // (item.plain: four traffic-light answers, the next step, rupees per lot). Read defensively: list reads may carry a
  // compact form, and an older server none (then null: the card shows what it showed before). ONE colour language:
  // GREEN fine, AMBER careful, RED against you, GREY unknown. Never a score.
  // T-2009 (owner 26 Oct: "none of the legends is showing green or orange"): the tones are the Desk's one tone vocabulary
  // (ok green, act orange, crit red: Desk.module.css .dot / .money, ui-core .ui-chip); the old words good / care / bad
  // matched no rule of the React Desk, so every dot drew grey
  const PLAIN_TONE = Object.freeze({GREEN: 'ok', AMBER: 'act', RED: 'crit', GREY: 'unk'});
  const PLAIN_QUESTIONS = Object.freeze({made_money: 'Has this kind of setup made money before?', gain_vs_loss: 'Is the possible gain bigger than the possible loss?',
    exit_easily: 'Can you get out easily?', on_time: 'Is it still on time?'});
  function plainOf(src, glossary) {
    const p = src && typeof src === 'object' ? (src.plain || src.payload?.plain || null) : null;
    if (!p || typeof p !== 'object') return null;
    // list reads carry the compact form {q: [[colour, answer] x4 in PLAIN_QUESTIONS order], next, rs: [at_stop, at_t1,
    // at_t2, lots]}; the detail read the full {questions: [{id, question, answer_text, colour, basis}], next_text, rupees}
    const ids = Object.keys(PLAIN_QUESTIONS);
    const qs = Array.isArray(p.questions) ? p.questions
      : Array.isArray(p.q) ? p.q.map((a, i) => (Array.isArray(a) ? {id: ids[i], colour: a[0], answer_text: a[1]} : a)) : [];
    const names = (glossary && glossary.questions) || PLAIN_QUESTIONS;
    const answers = qs.filter(q => q && typeof q === 'object').map(q => {
      const colour = String(q.colour || q.color || q.c || 'GREY').toUpperCase();
      return {id: String(q.id || ''), colour: PLAIN_TONE[colour] ? colour : 'GREY', tone: PLAIN_TONE[colour] || 'unk',
        question: String(q.question || names[q.id] || q.id || ''), text: String(q.answer_text || q.text || q.a || 'Unknown'), basis: q.basis ? String(q.basis) : ''};
    });
    // T-2507: the rupees at each level are the Trade levels card's and the money per lot the Size card's (the Money card
    // and its rupee lines are gone); the four answers fold into the Decision card
    return {answers, next: String(p.next_text || p.next || ''), label: String(p.label || 'Facts in plain words - not advice')};
  }
  function heldInstrument(r) {   // a /monitor position or a closed-today leg
    const ts = String(r.tradingsymbol || ''), ex = String(r.exchange || '').toUpperCase(), k = String(r.kind || '').toUpperCase();
    const short = (num(r.quantity) && r.quantity < 0) || String(r.side || '').toUpperCase() === 'SELL';
    if (k === 'EQUITY' || ex === 'NSE' || ex === 'BSE') return {kind: 'EQUITY', short: false};
    if (k === 'OPTION' || OPTION_SYM.test(ts)) return {kind: 'OPTION', short: Boolean(short)};
    if (k === 'FUTURE' || FUTURE_SYM.test(ts)) return {kind: 'FUTURE', short: Boolean(short)};
    return {kind: null, short: false};
  }
  function itemInstrument(item) {   // an inbox / queue row (idea to approve, decided today)
    const p = item.payload || {}, c = p.contract || {};
    if (sellMarked(item)) return {kind: 'OPTION', short: true};
    if (item.category === 'STOCK_IDEA' || item.segment === 'STOCK' || String(p.kind || '').toUpperCase() === 'EQUITY') return {kind: 'EQUITY', short: false};
    if (/^(CE|PE)$/.test(String(c.option_type || '')) || String(p.kind || '').toUpperCase() === 'OPTION' || item.category === 'OPTION_IDEA' || item.segment === 'FNO') return {kind: 'OPTION', short: false};
    return {kind: null, short: false};
  }
  function instrumentOf(row) {
    const s = (row && row.src) || {};
    switch (row && row.kind) {
      case 'closed': return heldInstrument(s);
      case 'ended': return itemInstrument(s);
      case 'waiting': {
        const k = String(s.idea?.kind || '').toUpperCase();
        if (k === 'EQUITY') return {kind: 'EQUITY', short: false};
        return k === 'OPTION' || s.idea?.contract || OPTION_SYM.test(String(s.tradingsymbol || '')) ? {kind: 'OPTION', short: false} : {kind: null, short: false};
      }
      case 'idea': case 'decided': return itemInstrument(s);
      case 'watch': return s.payload?.contract ? {kind: 'OPTION', short: false} : {kind: 'INDEX', short: false};   // a contract watch, or index levels
      case 'pick': return {kind: String(s.kind || '').toUpperCase() === 'OPTION' ? 'OPTION' : 'EQUITY', short: false};
      case 'observed': return s.option_type || s.contract || /^(CE|PE)$/.test(String(s.side || '')) ? {kind: 'OPTION', short: false} : {kind: 'EQUITY', short: false};
      case 'approaching': {
        const k = String(s.kind || '').toUpperCase();
        return k === 'OPTION' || (!k && s.contract) ? {kind: 'OPTION', short: false} : k === 'EQUITY' || !s.contract ? {kind: 'EQUITY', short: false} : {kind: null, short: false};
      }
      default: return {kind: null, short: false};
    }
  }
  // T-603: the unit of a row's figures, named on its levels line (title): premium for options, price for stocks
  const UNIT_WORDS = {OPTION: 'option premium ₹', EQUITY: 'stock price ₹', INDEX: 'index points', FUTURE: 'futures price ₹'};
  const unitOf = row => UNIT_WORDS[instrumentOf(row).kind] || 'unit unknown';
  // On load: the first unacknowledged CRITICAL row on the Desk, else the first row.
  function defaultSelection(desk) {
    const flat = viewRows(desk);
    const shown = new Set(flat.map(r => r.key));   // T-603: a CRITICAL row on another tab is not selected here (its banner shows on every tab)
    return (desk.criticalRows.find(r => shown.has(r.key)) || flat[0] || null)?.key || null;
  }
  // j / k across lanes in display order; never wraps. `order` (T-606) is a lane-id display order; without it the Desk's
  // lane order is used.
  const lanesInOrder = (desk, order) => (Array.isArray(order) && order.length
    ? order.map(id => desk.lanes.find(l => l.id === id)).filter(Boolean) : desk.lanes);
  // T-2009: the rows in the list's on-screen order: the Options section's lanes, then the Stocks (equity) section's
  // (desk-rows.js assetSections); T-541: the fold row is a toggle, not a case
  const viewRows = (desk, order) => R.assetSections(lanesInOrder(desk, order)).flatMap(s => s.lanes.flatMap(l => l.rows)).filter(r => r.kind !== 'closedGroup');
  function neighbour(desk, key, step, order) {
    const flat = viewRows(desk, order).map(r => r.key);
    const i = flat.indexOf(key);
    if (i < 0) return flat[0] || null;
    return flat[Math.max(0, Math.min(flat.length - 1, i + step))];
  }

  // T-1833: the day, carry and context facts live in desk-day.js (re-exported in the api below)
  const {GAP_TEXT, carryFacts, NIFTY_CONTEXT_WHY, CONTEXT_DECISION_TEXT, niftyContextCard, ADVISORY_TEXT, lossPatternBanner, weakEntryOf, chaseOf, guardWarnings, dayReviewView} = require('./desk-day.js');

  // T-1348: what one list card shows (four lines in a fixed-height card), for both Desks. Line 1 the contract; line 2 the
  // price with its age and source and the distance to the entry; line 3 E / SL / T1 (a held card: its backtest numbers,
  // T-1357); line 4 the side, the weak-entry chip (T-1322), the four plain answers as dots (T-1359) and at most two chips,
  // the row's own status chip always among them (audit 9 Oct).
  const STATUS_TONE = Object.freeze({ELIGIBLE: 'ok', PAPER: 'info', SKIP: 'mute'});
  const CHIP_TONE = f => (f === PAST_SL ? 'crit' : /^Price ran/.test(f) || /EXIT/.test(f) ? 'act' : 'info');
  function rowView(row, glossary, selected) {
    const weak = row.kind === 'idea' ? weakEntryOf(row.src) : null;
    const plain = row.kind === 'idea' ? plainOf(row.src, glossary || null) : null;
    const chips = [...(row.flags || []).map(f => [f, CHIP_TONE(f)]), ...(row.chip ? [[row.chip.text, row.chip.tone]] : []),
      ...(row.snoozed ? [['SNOOZED', 'mute']] : []), ...(row.capped ? [['CAPPED', 'mute']] : [])].slice(0, 2);
    if (row.chip && !chips.some(([t]) => t === row.chip.text)) chips[chips.length - 1] = [row.chip.text, row.chip.tone];
    const line2 = row.line2 || row.sub || '';
    const answers = plain && plain.answers.length ? plain.answers : [];
    return {
      weak, line2, subTitle: row.sub || line2, dist: row.dist || '',
      distTone: row.pastSl ? 'crit' : typeof row.distPct === 'number' && row.distPct <= 0.5 ? 'near' : '',
      // T-1580: a held card shows its levels like any card; the chip says the backtest loses, its figures are the tooltip
      // and the case file's Backtest gate line (T-2111: it is Watch only with that reason)
      line3: row.lvl || row.holdLine || '',
      line3Title: row.holdLine ? `Backtest: ${row.holdLine}${row.lvl ? ` · ${row.lvl} (${unitOf(row)})` : ''}` : row.lvl ? `${row.lvl} (${unitOf(row)})` : '',
      metric: row.metric, side: row.side || '',
      // T-2111: Ready to take says why (the passing checks), the risk for 1 lot and since when; Watch only says so with its
      // one blocking reason; T-2112: a watched idea's paper result and distances (labelled paper)
      take: row.desk && row.desk.action === 'TAKE' && !row.test ? {why: R.verdictText(row).why, risk: row.desk.risk,
        since: row.desk.readySince ? `Ready since ${istClock(row.desk.readySince)}` : 'Ready now'} : null,
      watch: R.verdictText(row).watch,
      // T-2690: the alert price against the price now, and how old the card's levels are when past their limit
      alertNow: row.alertNow || '', levelsAge: row.levelsAge || '', exposure: row.exposure || '', ideaLines: row.ideaLines || [],
      myStrategy: row.myStrategy || '',   // T-3144
      paper: row.desk && row.desk.action !== 'TAKE' ? row.desk.paper || '' : '',
      // T-2261 (owner 29 Oct 2026): the backtest verdict as advice on every card (amber when it loses or has no figure,
      // green when it makes money after costs); it never decides the lane
      backtest: row.desk && row.desk.backtest && !row.test ? row.desk.backtest : null,
      // T-1586: the one status word (Skip / Paper / Eligible) with its reason as the tooltip; display only
      // T-2243: a held list card has no status reason (case file only); its tooltip is the card's own backtest line
      status: row.ideaStatus ? {word: row.ideaStatus.word, tone: STATUS_TONE[row.ideaStatus.status] || 'mute', title: row.ideaStatus.reason || (row.holdLine ? `Backtest: ${row.holdLine}` : 'meets every backtest minimum')} : null,
      glyph: row.tier === 'acked' ? 'acked' : row.tier || 'none',
      glyphTitle: row.tier === 'acked' ? 'alert acknowledged' : row.tier ? `${row.tier} tier` : 'no alert',
      dots: answers.map(a => ({id: a.id, tone: a.tone})),
      dotsTitle: answers.map(a => `${a.question} ${a.text}`).join('\n'),
      dotsLabel: answers.map(a => `${a.question} ${a.colour.toLowerCase()}: ${a.text}`).join('. '),
      chips: chips.map(([text, tone]) => ({text, tone})),
      dim: Boolean(row.dim), test: Boolean(row.test), capped: Boolean(row.capped), pastSl: Boolean(row.pastSl),
      // T-2507 (design 8.4.1): days to expiry on every row with a contract ("Expires in 2 sessions", "Expires today")
      dte: row.expiry ? {text: row.expiry.text.split(' · ')[0], today: Boolean(row.expiry.today)} : null,
      ariaLabel: `${row.name}${row.side ? ` · ${row.side}` : ''}. ${row.chip ? row.chip.text : ''}${row.pastSl ? `. ${PAST_SL}` : ''}${weak ? `. ${weak.text}` : ''}`,
      sig: [row.name, row.side, line2, row.sub, row.dist, row.exposure, row.ideaLines, row.desk && [row.desk.action, row.desk.reason, row.desk.why, row.desk.risk, row.desk.readySince, row.desk.paper, row.desk.backtest && row.desk.backtest.text], row.lvl || row.holdLine || '', row.metric, row.chip, row.ideaStatus && row.ideaStatus.word, row.tier, row.flags, row.dim, row.alertNow, row.levelsAge, row.test, row.snoozed, row.capped, selected, weak && weak.text, plain && plain.answers.map(a => [a.colour, a.text])],
    };
  }
  const api = Object.freeze({RETIRED_ALERT_TYPES, INDEX_SPOT_NAMES, INDEX_EXCHANGE, UNDERLYING_ALIAS, indexRoot, newestEntryPerIdea, SETTINGS, SECTION_OF, sectionOf, FOLDED_BY_DEFAULT, ideaStage, endedCounts, lanesInOrder, viewRows, assetSections: R.assetSections, orderLane, groupAlerts, tierOfAlert, SERVICE_ALERT_KINDS, levelText, ideaSideOf, premiumFacts, hardToExitLine, unitOf, instrumentOf, plainOf, PLAIN_TONE, watchingRows, entryWaitRows, PAST_SL, pastStopBeforeEntry, premiumLine, toEntryText, backtestHoldLine, levelsOfItem, displayName, phaseOf, expiryFacts, decidedEntriesToday, buildDesk, defaultSelection, neighbour, capFold, floodGroups, closedReview, decisionNote, carryFacts, GAP_TEXT,
    niftyContextCard, NIFTY_CONTEXT_WHY, CONTEXT_DECISION_TEXT,
    ADVISORY_TEXT, lossPatternBanner, weakEntryOf, guardWarnings, dayReviewView, chaseOf, joinBacktestFamilies, joinSharedFacts,
    indexQuoteOf, rowView});
  module.exports = api;
})();
