// T-340 Trade coach: stage-aware, plain-language guidance on every card. EDUCATION ONLY: it never approves, blocks or
// recommends anything, makes no network call except one GET of its own content file, never polls, and never re-renders
// or reorders the host's rows (it only adds attributes / one strip per card, and everything it writes is textContent).
// Content (editable): /coach-content.json. Host hook: window.MIA_COACH.attach(element, {kind, stage?, item, ...}).
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api.pure;
  if (root && root.document) api.boot(root);
})(typeof window !== 'undefined' ? window : null, function () {
  'use strict';
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const STAGES = ['WATCHING', 'READY_TO_DECIDE', 'ENTERED', 'EXITING', 'CLOSED'];

  // ── pure logic (unit-tested in node) ───────────────────────────────────────────────────────────────────────────
  // The checklist reads ONLY the card's own values. Anything missing is 'unknown', never 'pass'.
  const gateCheck = (item, name) => {
    const c = ((item && item.risk_gate && item.risk_gate.checks) || []).find(x => x && x.name === name);
    if (!c) return null;
    return c.status === 'PASS' ? 'pass' : c.status === 'FAIL' ? 'warn' : 'unknown';
  };
  // T-363 (S-014, X6a): "pass" means the history SUPPORTS the setup (n at least the configured minimum AND an after-cost
  // expectancy that is not negative). Presence of a backtest is not evidence. Anything else is a warning that names the sign.
  const DEFAULT_MIN_N = 30;   // config/risk.yaml backtest_gate.min_trades; the host passes the live value as limits.backtest_min_trades
  function backtestFacts(item, minN) {
    const need = num(minN) && minN > 0 ? minN : DEFAULT_MIN_N;
    const b = item && item.backtest;
    if (!b || typeof b !== 'object') return {status: 'unknown', detail: 'No backtest block on this card.'};
    const layers = b.layers || {};
    const key = b.primary || Object.keys(layers)[0];
    const dev = key && layers[key] && layers[key].symbol && layers[key].symbol.development;
    if (!dev || !num(dev.n) || dev.n <= 0) return {status: 'warn', detail: 'Evidence: insufficient. No backtest evidence for this symbol and setup.'};
    const rate = num(dev.t1_rate) ? `, Target 1 first ${Math.round(dev.t1_rate * 100)}%` : '';
    const exp = num(dev.expectancy_rupees) ? `, ${dev.expectancy_rupees < 0 ? '-' : '+'}Rs ${Math.abs(Math.round(dev.expectancy_rupees)).toLocaleString('en-IN')} per lot after costs` : ', expectancy after costs unavailable';
    const facts = `n ${dev.n}${rate}${exp}`;
    if (num(dev.expectancy_rupees) && dev.expectancy_rupees < 0) return {status: 'warn', detail: `Evidence: negative. LOSES MONEY in MIA's own backtest (${facts}).`};
    if (dev.n < need) return {status: 'warn', detail: `Evidence: insufficient. ${facts} (small sample: fewer than the ${need} trades required)`};
    if (!num(dev.expectancy_rupees)) return {status: 'warn', detail: `Evidence: insufficient. ${facts}`};
    return {status: 'pass', detail: `Evidence: not negative after costs (still unproven). ${facts}`};
  }
  function evaluateChecklist(ctx) {
    const item = ctx.item || {}, lv = ctx.levels || {}, lim = ctx.limits || {};
    const money = v => `Rs ${Math.round(v).toLocaleString('en-IN')}`;
    const out = {};
    const sizing = item.sizing && typeof item.sizing === 'object' ? item.sizing : {};
    // reward:risk vs the configured minimum, with the break-even win rate AFTER costs from the server's sizing block (T-400.10)
    if (!num(lv.rr) || !num(lim.min_risk_reward)) out.reward_risk = {status: 'unknown', detail: 'Reward:risk or the configured minimum is not available.'};
    else {
      const be = sizing.break_even_hit_rate_after_costs;
      out.reward_risk = {status: lv.rr >= lim.min_risk_reward ? 'pass' : 'warn',
        detail: `${lv.rr.toFixed(2)} vs minimum ${lim.min_risk_reward} · break-even win rate after costs `
          + (num(be) ? `${Math.round(be * 100)}%` : `UNAVAILABLE (about ${Math.round(100 / (1 + lv.rr))}% before costs)`)};
    }
    // one lot's all-in loss at the stop (stop + charges + slippage, sizing.planned_risk_per_lot) as a FACT. T-882 / T-924: no
    // personal limit exists to compare it with, so the item says whether the figure is known (never "within" anything).
    const perLot = sizing.planned_risk_per_lot;
    if (!num(perLot)) out.stop_risk = {status: 'unknown', detail: 'One-lot all-in loss at the stop is UNAVAILABLE.'};
    else out.stop_risk = {status: 'pass', detail: `${money(perLot)} lost on one lot if the stop is hit (charges + slippage included)`};
    const q = item.liquidity && item.liquidity.verdict ? String(item.liquidity.verdict).toUpperCase() : '';
    out.quote = !q ? {status: 'unknown', detail: 'No live quote on this card.'}
      : {status: q === 'OK' ? 'pass' : 'warn', detail: `Quote ${q.replaceAll('_', ' ')}${num(item.liquidity.spread_pct) ? ` · spread ${item.liquidity.spread_pct.toFixed(2)}%` : ''}`};
    out.backtest = backtestFacts(item, lim.backtest_min_trades);
    const gate = (name, label) => { const s = gateCheck(item, name); return {status: s || 'unknown', detail: s ? `Risk gate: ${label} ${s === 'pass' ? 'clear' : s === 'warn' ? 'failed' : 'unavailable'}` : `${label}: no risk-gate result on this card.`}; };
    out.last_entry = gate('last_entry_time', 'last entry time');
    out.ban = gate('fo_ban', 'F&O ban list');
    const sz = item.sizing;
    if (!sz || typeof sz !== 'object' || !('fit' in sz || num(sz.lots_that_fit))) out.lots = {status: 'unknown', detail: 'No sizing block on this card.'};
    else if (sz.fit === 'DOES_NOT_FIT' || (num(sz.lots_that_fit) && sz.lots_that_fit < 1)) out.lots = {status: 'warn', detail: 'Does not fit: less than one lot.'};
    else if (num(sz.lots_that_fit) && sz.lots_that_fit >= 1) out.lots = {status: 'pass', detail: `${sz.lots_that_fit} ${sz.unit === 'shares' ? 'shares' : 'lot(s)'} fit`};
    else out.lots = {status: 'unknown', detail: 'Sizing not available.'};
    return out;
  }
  function stageFor(kind, item) {
    if (kind === 'approval') return 'READY_TO_DECIDE';
    if (kind === 'pick') {
      const st = String((item && item.status) || '').toUpperCase();
      if (st === 'TRIGGERED') return 'READY_TO_DECIDE';
      if (st === 'ACTIVE') return 'ENTERED';
      if (['T1', 'T2', 'T3'].includes(st)) return 'EXITING';
      if (['STOP', 'INVALID', 'EXPIRED', 'CAP_REACHED'].includes(st)) return 'CLOSED';
      return 'WATCHING';
    }
    if (kind === 'position') {
      if (!item) return 'ENTERED';
      if (item.closing) return 'CLOSED';
      const act = item.verdict && item.verdict.action;
      if ((item.early_exit && Array.isArray(item.early_exit.active) && item.early_exit.active.length) || act === 'EXIT' || act === 'BOOK') return 'EXITING';
      return 'ENTERED';
    }
    return 'WATCHING';
  }
  const lookAtIds = (content, stage, kind) => {
    const s = content && content.stages && content.stages[stage];
    if (!s) return [];
    return (s.by_kind && s.by_kind[kind]) || s.look_at || [];
  };
  // Every id the code itself refers to (checklist ids are in the content, field ids in the finders below).
  const FINDERS = {
    approval: {
      reward_risk: r => byLabel(r, '.idea-kpi-label', 'Reward : risk'),
      stop_distance: r => byLabel(r, '.idea-kpi-label', 'Stop'),
      stop_risk: r => r.querySelector('.approval-risk'),
      sizing: r => r.querySelector('.approval-sizing'),
      quote: r => r.querySelector('.approval-quote .quote-chip') || r.querySelector('.approval-quote'),
      backtest: r => r.querySelector('.approval-backtest .bt-chip'),
      flags: r => r.querySelector('.approval-blocked') || r.querySelector('.approval-gate'),
      lot_size: r => r.querySelector('.idea-lot'),
    },
    pick: {
      trigger_level: r => byLabel(r, '.pk-fig em', 'Trigger'),
      distance_to_trigger: r => byLabel(r, '.pk-fig em', 'To trigger'),
      reward_risk: r => byLabel(r, '.pk-fig em', 'R:R'),
      rel_volume: r => byLabel(r, '.pk-fig em', 'Rel vol'),
      market_alignment: r => byLabel(r, '.pk-plabel', 'Market'),
      backtest: r => r.querySelector('.pk-backtest'),
      flags: r => r.querySelector('.pk-blocked h5'),
      score: r => byLabel(r, '.pk-fig em', 'Score'),
      lot_size: r => r.querySelector('.pk-contract'),
    },
    position: {
      current_stop: r => r.querySelector('.mon-facts'),
      verdict: r => r.querySelector('.mon-verdict-line:not(.early-exit-line)'),
      early_exit: r => r.querySelector('.early-exit-line'),
      time_in_trade: () => null,
    },
  };
  function byLabel(root, sel, text) {
    const want = text.toLowerCase();
    for (const n of root.querySelectorAll(sel)) if (n.textContent.trim().toLowerCase().startsWith(want)) return n;
    return null;
  }
  const referencedIds = () => {
    const s = new Set();
    Object.values(FINDERS).forEach(m => Object.keys(m).forEach(k => s.add(k)));
    return [...s];
  };
  const pure = {STAGES, evaluateChecklist, stageFor, lookAtIds, referencedIds, backtestFacts, FINDERS: () => FINDERS};

  // ── browser part ───────────────────────────────────────────────────────────────────────────────────────────────
  function boot(win) {
    const doc = win.document;
    const KEY = 'mia.coach.learn';   // a UI preference only; nothing sensitive is stored
    const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
    let content = null, loading = null;
    const ctxs = new Set();
    let learn = true;
    try { const v = win.localStorage.getItem(KEY); learn = v === null ? true : v === '1'; } catch { /* default ON */ }
    const setLearn = (on, save) => {
      learn = on;
      doc.body && doc.body.classList.toggle('coach-learn', on);
      if (save) { try { win.localStorage.setItem(KEY, on ? '1' : '0'); } catch { /* preference only */ } }
      if (toggle) { toggle.setAttribute('aria-pressed', String(on)); toggle.textContent = `Learn ${on ? 'ON' : 'OFF'}`; }
      ctxs.forEach(refresh);
    };
    let toggle = null;
    function mountToggle() {
      if (toggle || !content) return;
      toggle = el('button', 'coach-toggle');
      toggle.type = 'button';
      toggle.title = content.ui.learn_title;
      toggle.addEventListener('click', () => setLearn(!learn, true));
      const host = doc.querySelector('.topbar-right');
      if (host) host.prepend(toggle); else { toggle.classList.add('is-floating'); doc.body.appendChild(toggle); }
      setLearn(learn, false);
    }

    // one shared tooltip (role=tooltip) and one shared popover (role=dialog, non-modal, no focus trap)
    const tip = el('div', 'coach-tip'); tip.id = 'coach-tip'; tip.setAttribute('role', 'tooltip'); tip.hidden = true;
    const pop = el('div', 'coach-pop'); pop.id = 'coach-pop'; pop.setAttribute('role', 'dialog'); pop.setAttribute('aria-label', 'Trade coach'); pop.hidden = true;
    let tipFor = null, tipPinned = false, popFor = null, hoverTimer = null;
    const canHover = () => !(win.matchMedia && win.matchMedia('(hover: none)').matches);

    function place(panel, anchor) {
      // positioned inside the VISUAL viewport (a phone page can be laid out wider than the screen)
      const vv = win.visualViewport, vw = vv ? vv.width : doc.documentElement.clientWidth, vh = vv ? vv.height : win.innerHeight;
      const ox = vv ? vv.offsetLeft : 0, oy = vv ? vv.offsetTop : 0;
      panel.style.visibility = 'hidden'; panel.hidden = false;
      panel.style.width = `${Math.min(360, vw - 16)}px`;
      const r = anchor.getBoundingClientRect(), w = panel.offsetWidth, h = panel.offsetHeight;
      const left = Math.max(ox + 8, Math.min(r.left, ox + vw - w - 8));
      let top = r.bottom + 6;
      if (top + h > oy + vh - 8 && r.top - h - 6 >= oy + 8) top = r.top - h - 6;
      top = Math.max(oy + 8, Math.min(top, oy + vh - h - 8));   // never off-screen: slide when neither side has room
      panel.style.left = `${Math.round(left)}px`; panel.style.top = `${Math.round(top)}px`;
      panel.style.visibility = '';
    }
    function fieldBody(id, box) {
      const f = content.fields[id];
      if (!f) return false;
      box.append(el('strong', 'coach-title', f.label));
      [['Why it matters', f.why], ['Good looks like', f.good], ['Be careful when', f.bad], ['If it is bad', f.if_bad]].forEach(([h, t]) => {
        if (!t) return;
        const p = el('p', 'coach-line'); p.append(el('b', null, `${h}: `), doc.createTextNode(t)); box.appendChild(p);
      });
      box.appendChild(el('p', 'coach-foot', content.disclaimer));
      return true;
    }
    function showTip(target, pinned) {
      if (!content) return;
      const id = target.getAttribute('data-coach-id');
      const box = el('div');
      if (!fieldBody(id, box)) return;
      hideTip(true);
      tip.replaceChildren(box);
      tipFor = target; tipPinned = Boolean(pinned);
      target.setAttribute('aria-describedby', 'coach-tip');
      place(tip, target);
    }
    function hideTip(force) {
      if (tipPinned && !force) return;
      clearTimeout(hoverTimer);
      if (tipFor) tipFor.removeAttribute('aria-describedby');
      tip.hidden = true; tipFor = null; tipPinned = false;
    }
    function hidePop() { if (popFor) popFor.setAttribute('aria-expanded', 'false'); pop.hidden = true; popFor = null; }
    function openPop(button, build) {
      if (popFor === button) { hidePop(); return; }
      hidePop(); hideTip(true);
      const box = el('div'); build(box);
      box.appendChild(el('p', 'coach-foot', content.disclaimer));
      pop.replaceChildren(box);
      popFor = button; button.setAttribute('aria-expanded', 'true');
      place(pop, button);
    }

    // ── per-card strip ────────────────────────────────────────────────────────────────────────────────────────────
    const resolve = c => ({item: typeof c.item === 'function' ? c.item() : c.item});
    function cardState(c) {
      const {item} = resolve(c);
      const stage = c.stage ? (typeof c.stage === 'function' ? c.stage() : c.stage) : stageFor(c.kind, item);
      return {item, stage: STAGES.includes(stage) ? stage : 'WATCHING'};
    }
    function refresh(c) {
      if (!content || !c.el.isConnected) return;
      const {item, stage} = cardState(c), fmap = FINDERS[c.kind] || {};
      c.stage_ = stage;
      const scope = c.scope ? c.scope() : c.el;
      if (!scope) return;
      // 1) info affordance on every field this card has
      Object.keys(fmap).forEach(id => {
        const node = fmap[id](scope);
        if (node && node.getAttribute('data-coach-id') !== id) {
          node.setAttribute('data-coach-id', id);
          node.classList.add('coach-field');
          if (!node.hasAttribute('tabindex') && !node.matches('a,button,input,select,textarea')) node.tabIndex = 0;
        }
      });
      // 2) numbered priority badges (CSS shows them only in Learn mode)
      scope.querySelectorAll('[data-coach-n]').forEach(n => n.removeAttribute('data-coach-n'));
      const ids = lookAtIds(content, stage, c.kind);
      ids.forEach((id, i) => {
        const node = fmap[id] ? fmap[id](scope) : null;
        if (node) { node.setAttribute('data-coach-n', String(i + 1)); }
      });
      c.ids = ids;
      c.look.textContent = `${content.ui.look_at} (${ids.length})`;
      c.next.textContent = `${content.ui.next_step}: ${content.stages[stage].next_step}`;
      c.next.hidden = !learn;
      c.strip.dataset.stage = stage;
    }
    function attach(element, ctx) {
      if (!element || !ctx) return;
      for (const c of ctxs) if (c.el === element) { c.kind = ctx.kind; c.item = ctx.item; c.stage = ctx.stage; c.levels = ctx.levels; c.limits = ctx.limits; c.scope = ctx.scope; if (c.strip && !c.strip.isConnected) element.prepend(c.strip); refresh(c); return; }
      const c = {el: element, kind: ctx.kind, item: ctx.item, stage: ctx.stage, levels: ctx.levels, limits: ctx.limits, scope: ctx.scope, ids: []};
      ctxs.add(c);
      const make = () => {
        c.strip = el('div', 'coach-strip');
        c.look = el('button', 'coach-btn coach-look', 'Look at');
        c.look.type = 'button'; c.look.setAttribute('aria-expanded', 'false'); c.look.setAttribute('aria-controls', 'coach-pop');
        c.look.addEventListener('click', ev => { ev.stopPropagation(); openPop(c.look, box => lookAtBody(c, box)); });
        c.strip.appendChild(c.look);
        if (c.kind === 'approval') {
          c.check = el('button', 'coach-btn', content.checklist.title);
          c.check.type = 'button'; c.check.setAttribute('aria-expanded', 'false'); c.check.setAttribute('aria-controls', 'coach-pop');
          c.check.addEventListener('click', ev => { ev.stopPropagation(); openPop(c.check, box => checklistBody(c, box)); });
          c.strip.appendChild(c.check);
        } else if (c.kind === 'position') {
          c.guide = el('button', 'coach-btn', content.tracking_guide.title);
          c.guide.type = 'button'; c.guide.setAttribute('aria-expanded', 'false'); c.guide.setAttribute('aria-controls', 'coach-pop');
          c.guide.addEventListener('click', ev => { ev.stopPropagation(); openPop(c.guide, box => guideBody(c, box)); });
          c.strip.appendChild(c.guide);
        }
        c.next = el('span', 'coach-next');
        c.strip.appendChild(c.next);
        c.strip.addEventListener('click', ev => ev.stopPropagation());
        element.prepend(c.strip);
        refresh(c);
        // the host flips a row's class when its status changes: re-evaluate the stage then (no polling)
        const watch = c.watch ? c.watch() : (c.kind === 'pick' ? element.closest('.pk-item') && element.closest('.pk-item').querySelector('.pk-row') : null);
        if (watch && win.MutationObserver) new win.MutationObserver(() => refresh(c)).observe(watch, {attributes: true, attributeFilter: ['class']});
      };
      load().then(() => { if (content) { mountToggle(); make(); } });
    }
    function lookAtBody(c, box) {
      const {stage} = cardState(c), st = content.stages[stage];
      box.append(el('strong', 'coach-title', st.title));
      const ol = el('ol', 'coach-list');
      lookAtIds(content, stage, c.kind).forEach(id => {
        const f = content.fields[id]; if (!f) return;
        const li = el('li'); li.append(el('b', null, `${f.label}: `), el('span', null, `${f.why.split('. ')[0].replace(/\.$/, '')}.`));
        ol.appendChild(li);
      });
      box.appendChild(ol);
      box.appendChild(el('p', 'coach-line', st.next_step));
    }
    function checklistBody(c, box) {
      const res = evaluateChecklist({item: resolve(c).item, levels: typeof c.levels === 'function' ? c.levels() : c.levels, limits: typeof c.limits === 'function' ? c.limits() : c.limits});
      box.appendChild(el('strong', 'coach-title', content.checklist.title));
      const ul = el('ul', 'coach-checks');
      content.checklist.items.forEach(it => {
        const r = res[it.id] || {status: 'unknown', detail: ''};
        const li = el('li', `coach-check is-${r.status}`);
        li.append(el('span', 'coach-status', content.ui[r.status]), el('span', 'coach-check-label', it.label), el('span', 'coach-check-detail', r.status === 'unknown' ? `${r.detail} ${content.ui.unknown_note}` : r.detail));
        ul.appendChild(li);
      });
      box.append(ul, el('p', 'coach-line', content.checklist.footer));
    }
    function guideBody(c, box) {
      const g = content.tracking_guide;
      box.append(el('strong', 'coach-title', g.title), el('p', 'coach-line', g.intro));
      const ol = el('ol', 'coach-list');
      g.steps.forEach(s => { const li = el('li'); li.append(el('b', null, `${(content.fields[s.field] || {}).label || s.field}: `), el('span', null, s.text)); ol.appendChild(li); });
      box.appendChild(ol);
    }

    // ── delegated interaction (survives host re-renders) ───────────────────────────────────────────────────────────
    const fieldOf = t => (t && t.closest ? t.closest('[data-coach-id]') : null);
    doc.addEventListener('mouseover', ev => {
      if (!canHover() || tipPinned) return;
      const f = fieldOf(ev.target);
      if (!f) return;
      clearTimeout(hoverTimer); hoverTimer = setTimeout(() => showTip(f, false), 250);
    });
    doc.addEventListener('mouseout', ev => { if (fieldOf(ev.target) && !tipPinned) hideTip(false); });
    // T-969: a press (mouse, or the mousedown a phone synthesises for a tap) focuses the field BEFORE the release. Opening
    // the tooltip on that focus changed the page under the finger mid-press: when the tooltip had no room above or below it
    // slid over its own field, the release landed on the tooltip, the click went to <body> and the tooltip closed again
    // ("tooltip opens" timed out when async content left the card at that height). A press opens it on the click instead;
    // keyboard and programmatic focus still open it at once.
    let pressed = null;
    doc.addEventListener('mousedown', ev => { pressed = fieldOf(ev.target); }, true);
    doc.addEventListener('mouseup', () => { pressed = null; }, true);
    doc.addEventListener('keydown', () => { pressed = null; }, true);
    doc.addEventListener('focusin', ev => {
      const f = fieldOf(ev.target);
      if (f && f === pressed) { pressed = null; return; }
      if (f && !tipPinned) showTip(f, false);
    });
    doc.addEventListener('focusout', ev => { if (fieldOf(ev.target) && !tipPinned) hideTip(false); });
    doc.addEventListener('click', ev => {
      const f = fieldOf(ev.target);
      if (f) {
        ev.preventDefault(); ev.stopPropagation();   // capture phase: a click on a coach field never toggles the host row
        if (tipFor === f && tipPinned) hideTip(true); else showTip(f, true);
        return;
      }
      if (tipPinned && !tip.contains(ev.target)) hideTip(true);
      if (popFor && !pop.contains(ev.target) && !popFor.contains(ev.target)) hidePop();
    }, true);
    doc.addEventListener('keydown', ev => {
      if (ev.key === 'Escape') { const back = popFor || (tipPinned ? tipFor : null); hideTip(true); hidePop(); if (back && back.isConnected) back.focus(); return; }
      if ((ev.key === 'Enter' || ev.key === ' ') && fieldOf(ev.target) === ev.target) {
        ev.preventDefault(); ev.stopPropagation();
        if (tipFor === ev.target && tipPinned) hideTip(true); else showTip(ev.target, true);
      }
    }, true);
    // follow the anchor while the page scrolls (an event, not polling); close only when the anchor leaves the screen
    let scrollQueued = false;
    win.addEventListener('scroll', ev => {
      if ((tip.hidden && pop.hidden) || scrollQueued || tip.contains(ev.target) || pop.contains(ev.target)) return;
      scrollQueued = true;
      win.requestAnimationFrame(() => {
        scrollQueued = false;
        for (const [panel, anchor, close] of [[tip, tipFor, () => hideTip(true)], [pop, popFor, hidePop]]) {
          if (panel.hidden || !anchor) continue;
          const r = anchor.getBoundingClientRect();
          if (!anchor.isConnected || r.bottom < 0 || r.top > win.innerHeight) close(); else place(panel, anchor);
        }
      });
    }, true);
    win.addEventListener('resize', () => { hideTip(true); hidePop(); });

    function load() {
      if (content) return Promise.resolve();
      if (!loading) {
        loading = win.fetch('/coach-content.json', {cache: 'no-cache'}).then(r => (r.ok ? r.json() : null)).then(j => {
          if (j && j.stages && j.fields) { content = j; doc.body.append(tip, pop); doc.body.classList.toggle('coach-learn', learn); }
        }).catch(() => {});
      }
      return loading;
    }
    win.MIA_COACH = {attach, decorate: () => ctxs.forEach(refresh), learn: () => learn, setLearn: on => setLearn(Boolean(on), true), ready: () => load().then(() => Boolean(content))};
    if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', () => load().then(mountToggle)); else load().then(mountToggle);
  }
  return {pure, boot};
});
