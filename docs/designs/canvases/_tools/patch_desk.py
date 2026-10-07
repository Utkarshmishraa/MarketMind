import os
p = os.path.join(os.path.dirname(__file__), 'desk-design', 'project', 'Main.dc.html')
s = open(p, encoding='utf-8').read()


def rep(old, new):
    global s
    assert s.count(old) >= 1, old[:90]
    s = s.replace(old, new, 1)


rep('.foot{margin-top:12px;', '''.pill-btn{cursor:pointer;font:inherit;font-size:12px}
.pill-btn:hover{background:var(--s3);color:var(--tx)}
.learnbtn[aria-pressed="true"]{background:#173a33;border-color:#2e6b5d;color:#bff0dc}
.why{background:transparent;border:1px solid #3a4352;color:var(--mu);border-radius:999px;font-size:11px;padding:0 8px;min-height:22px;cursor:pointer}
.why:hover,.why[aria-expanded="true"]{color:var(--tx);border-color:#5b6677}
.whytext{margin:8px 0 0;font-size:12.5px;color:#d9e2ee;background:#17212c;border:1px solid #2c3e52;border-radius:6px;padding:7px 10px}
.whytext a{color:var(--dec)}
.learnline{margin:6px 0 0;font-size:12.5px;color:#bfe9d8;background:#132620;border:1px solid #23463b;border-radius:6px;padding:6px 10px}
.glossrow{display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:8px 14px;border-bottom:1px solid var(--line);font-size:12px;color:var(--dim)}
.gchip{background:var(--s2);border:1px dashed #4a5566;color:var(--mu);border-radius:999px;padding:2px 9px;font-size:12px;cursor:help}
.gchip:hover{color:var(--tx)}
.pop{margin:10px 14px 0;background:#18202b;border:1px solid #34506c;border-radius:8px;padding:10px 12px;display:grid;gap:4px;position:relative}
.pop h4{margin:0;font-size:13.5px;padding-right:60px}
.pop p{margin:0;font-size:12.5px;color:#d5dde8}
.pop .src{font-size:11.5px;color:var(--dim);font-family:"IBM Plex Mono",monospace}
.pop .x{position:absolute;top:6px;right:6px}
.tour{margin-top:8px;display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;background:#16222f;border:1px solid #2d4f70;border-radius:8px;padding:8px 12px;color:#d6ebff}
.tour .grow{flex:1 1 300px}
.nudge{font-size:12.5px;color:var(--mu)}
.foot{margin-top:12px;''')

rep('<span class="pill mode">SHADOW · forwarding OFF · no orders</span>',
    '<button type="button" class="pill pill-btn mode" onClick="{{termShadow}}" aria-label="What SHADOW mode means">SHADOW · forwarding OFF · no orders</button>')
rep('''      <span class="pill demo">DEMO DATA</span>
    </div>
  </header>''', '''      <button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn mode {{learnWord}}</button>
      <button type="button" class="pill pill-btn" onClick="{{startTour}}">Tour</button>
      <span class="pill demo">DEMO DATA</span>
    </div>
  </header>
  <sc-if value="{{showNudge}}" hint-placeholder-val="{{true}}">
    <div class="tour" role="status"><span class="grow nudge">The market is open. Learn mode adds explanation lines; switch to compact for the session? The why-buttons and the glossary stay available either way.</span><button type="button" class="btn" onClick="{{toggleLearn}}">Compact for now</button><button type="button" class="btn" onClick="{{hideNudge}}">Keep Learn on</button></div>
  </sc-if>
  <sc-if value="{{tourOn}}" hint-placeholder-val="{{false}}">
    <div class="tour" role="dialog" aria-label="Desk tour" aria-modal="false"><strong>Tour {{tourN}} of 4</strong><span class="grow">{{tourText}}</span><button type="button" class="btn" onClick="{{tourNext}}">{{tourNextLabel}}</button><button type="button" class="btn" onClick="{{tourSkip}}">Skip</button></div>
  </sc-if>''')

rep('''          <sc-for list="{{sel.tags}}" as="t" hint-placeholder-count="3"><span class="{{t.cls}}">{{t.text}}</span></sc-for>
        </div>''', '''          <sc-for list="{{sel.tags}}" as="t" hint-placeholder-count="3"><span class="{{t.cls}}">{{t.text}}</span></sc-for>
          <button type="button" class="why" aria-expanded="{{rowWhyOpen}}" onClick="{{toggleRowWhy}}">Why am I seeing this?</button>
        </div>''')
rep('''        <sc-if value="{{hasCopied}}" hint-placeholder-val="{{false}}"><div class="copied" role="status">{{copiedText}}</div></sc-if>
      </div>''', '''        <sc-if value="{{hasCopied}}" hint-placeholder-val="{{false}}"><div class="copied" role="status">{{copiedText}}</div></sc-if>
      </div>
      <sc-if value="{{rowWhyShown}}" hint-placeholder-val="{{false}}"><p class="whytext" style="margin:10px 14px 0">{{sel.why}} <a href="#glossary" onClick="{{openGloss}}">Learn more</a></p></sc-if>
      <sc-if value="{{learn}}" hint-placeholder-val="{{true}}">
        <div class="glossrow"><span>Terms in this case:</span>
          <sc-for list="{{sel.terms}}" as="g" hint-placeholder-count="3"><button type="button" class="gchip" onClick="{{g.open}}">{{g.label}}</button></sc-for>
        </div>
      </sc-if>
      <sc-if value="{{hasTerm}}" hint-placeholder-val="{{false}}">
        <div class="pop" role="note" aria-label="Glossary">
          <h4>{{term.title}}</h4>
          <p>{{term.plain}}</p>
          <p><strong>In MarketMind:</strong> {{term.inProduct}}</p>
          <p class="src">Example: {{term.example}}</p>
          <p class="src">Source: {{term.source}}</p>
          <button type="button" class="why x" onClick="{{closeTerm}}" aria-label="Close the glossary card">Close</button>
        </div>
      </sc-if>''')

rep('<div class="st-head"><span class="st-n">{{st.n}}</span><h3>{{st.title}}</h3><span class="{{st.badgeCls}}">{{st.badge}}</span></div>',
    '''<div class="st-head"><span class="st-n">{{st.n}}</span><h3>{{st.title}}</h3><span class="{{st.badgeCls}}">{{st.badge}}</span><button type="button" class="why" aria-expanded="{{st.whyOpen}}" onClick="{{st.whyClick}}" aria-label="{{st.whyAria}}">why?</button></div>
              <sc-if value="{{st.showWhy}}" hint-placeholder-val="{{false}}"><p class="whytext">{{st.why}}</p></sc-if>
              <sc-if value="{{st.showLearn}}" hint-placeholder-val="{{true}}"><p class="learnline">{{st.learn}}</p></sc-if>''')
rep('.st-head .r-chip{margin-left:auto}', '.st-head .r-chip{margin-left:auto}\n.st-head .why{flex:none}')

rep("this.state = { sel: 'P1', tier: 'all', acks: {}, snoozes: {}, decisions: {}, copied: '', test: false, tf: '5m' };",
    "this.state = { sel: 'P1', tier: 'all', acks: {}, snoozes: {}, decisions: {}, copied: '', test: false, tf: '5m', learn: true, nudge: true, term: '', rowWhy: false, stepWhy: '', tour: 0 };")

rep('  put(patch) { this.setState(patch); }', r'''  put(patch) { this.setState(patch); }
  glossary() {
    return {
      shadow: ['SHADOW mode', 'The system records and analyses every signal, but nothing is sent to Telegram and nothing is traded.', 'Trading mode is SHADOW by default and cannot be changed from this page. Approvals are recorded only.', 'An approved idea waits for you to buy it in Kite yourself.', 'CLAUDE.md safe defaults; risk.yaml modes'],
      rmult: ['R-multiple', 'Your result divided by the risk you planned (entry minus stop, times quantity). +1R means you made what you risked; -1R means you lost it.', 'R needs a stop recorded at entry. Trades without one show "R unknown"; it is never guessed afterwards.', 'Entry 118.20, stop 104.00: 1R = 14.20 per unit. Exit at 132.40 = +1.0R.', 'Tracker analytics limitations; T-353'],
      stop: ['Stop and trail', 'The stop is the price at which the plan says the trade is wrong. A trail moves the stop towards profit after a target is reached.', 'Stops are the rule stop and its trail only. MarketMind never tightens a stop to fit your budget; the budget changes how many lots fit.', 'Stop 184.00; after T1 the trail can move it to cost (205.50).', 'R-083; ideas.yaml exits.trailing'],
      ack: ['Approval vs acknowledge', 'Approve = your decision on an idea, recorded. Acknowledge = "I have seen this alert": it stops the sound and the banner.', 'Neither places an order. Acknowledging hides nothing: the row keeps its state.', 'Ack a STOP REACHED alert: the banner goes, the row still says STOP REACHED.', 'T-283; alerts.yaml'],
      unavail: ['UNAVAILABLE and fail-closed', 'UNAVAILABLE means a check could not run (for example the ban list did not load).', 'Alert-quality gates fail closed: an UNAVAILABLE check never counts as PASS. You may still approve with a written reason unless the idea is BLOCKED.', 'Ban list not loaded: the gate shows UNAVAILABLE, not PASS.', 'D-006; risk_gate.py'],
      early: ['Early-exit warning', 'A prompt that something moved against an open trade before the stop (VWAP lost, momentum turned, index against).', 'Display only; it never moves your stop. In MIA\'s own study acting on every warning lost R (small sample), so it is a reason to look, not a rule to exit.', 'NIFTY closed a 5m bar below VWAP at 11:35 while you hold a CE.', 'T-331; early_exit.yaml; 14-early-exit-study.md'],
      unproven: ['Rule match (unproven)', 'A rule found this setup. That does not mean the setup makes money.', 'Every idea shows its backtest sample (n), the result after costs and its interval. "No edge shown" is the honest default.', 'n 38, -0.04 R per trade after costs, interval -0.31 to +0.23.', 'D-008, D-009; T-363'],
      advisory: ['Advisory limit', 'An amount you chose (per trade, per day), shown for information.', 'Personal limits are never gates: nothing is blocked and your trade count is not policed. They decide how many lots fit, not whether you may trade.', 'Per-trade amount 1,500: 1 lot risks 1,450, so 1 lot fits.', 'D-006; risk_budget.yaml'],
      tiers: ['Alert tiers', 'CRITICAL interrupts (sound, banner). ACTION is visible and quiet. DECIDE is a highlight. INFO never interrupts.', 'Only alerts about trades you hold can be CRITICAL or ACTION.', 'Rule stop reached on a held trade = CRITICAL.', 'alerts.yaml tiers']
    };
  }''')

rep('''    var s = null;
    for (var i = 0; i < subs.length; i++) if (subs[i].id === st.sel) s = subs[i];''', r'''    var WHY = {
      P1: 'You hold this trade and its price reached the rule stop, so it is CRITICAL (alerts.yaml tiers.critical). The decision to exit is yours.',
      P2: 'You hold this trade and the early-exit rule saw NIFTY lose VWAP against it: an ACTION prompt to look, not a stop (early_exit.yaml).',
      P3: 'A Kite fill opened this trade. It has no stop, so its risk and R cannot be measured yet.',
      W1: 'You approved this idea at 11:31 and no Kite fill for it has been seen; it lapses at 12:01 if not entered.',
      A1: 'A rule matched and every quality check passed, so the idea waits for your decision. Approval records it only.',
      A2: 'A rule matched but the backtest sample is too small (n 9 of 30), so the idea is HELD.',
      A3: 'A rule matched but the option is too illiquid (spread 3.8% over the 2.0% limit), so it cannot be approved.',
      X1: 'Today\'s index plan: levels to watch. A watch is information only.',
      X2: 'One of today\'s five picks is near its trigger. Picks come from an unproven selection rule.',
      X3: 'The signal engine observed this setup. The engine is observe-only and never approvable.',
      D1: 'This trade of yours closed today; its outcome and review are in step 7.',
      D2: 'This idea lapsed: its entry was not triggered before its cut-off.'
    };
    var TERMS = { P1: ['stop', 'rmult', 'ack', 'tiers'], P2: ['early', 'stop', 'rmult'], P3: ['stop', 'rmult'], W1: ['ack', 'unproven', 'advisory'],
      A1: ['unproven', 'advisory', 'ack', 'unavail'], A2: ['unproven', 'unavail', 'advisory'], A3: ['unavail', 'unproven'], X1: ['tiers'], X2: ['unproven'], X3: ['unproven'], D1: ['rmult', 'stop'], D2: ['unproven'] };
    var LEARN = { alert: 'An alert says something changed on this row. Acknowledge means "I have seen it"; it never changes the trade.',
      idea: 'The idea is a rule match: the setup, the price that would confirm it, and the underlying level that makes it wrong.',
      evid: 'Gates check alert quality (ban list, time, spread, volume). A check that cannot run is UNAVAILABLE and never counts as PASS.',
      risk: 'Risk = (entry - stop) x quantity. Your per-trade amount is advisory: it changes how many lots fit, never the stop.',
      dec: 'Approval records your decision. MarketMind never places an order; you buy in Kite yourself.',
      trade: 'P&L comes from your Kite fills (gross). Charges are taken off at the close for net.',
      out: 'Outcome in R: the result divided by the planned risk. +1R means you made what you risked.' };
    var STEPWHY = { now: 'Needs you now. ', warn: 'Worth a look. ', dec: 'Your decision is pending. ', na: 'Not applicable. ', done: 'Done. ', wait: 'Waiting. ' };
    var G = this.glossary();
    var s = null;
    for (var i = 0; i < subs.length; i++) if (subs[i].id === st.sel) s = subs[i];''')

rep('''      var hasBar = Boolean(x.bar);
      return { n: String(idx + 1),''', '''      var hasBar = Boolean(x.bar);
      var wkey = s.id + ':' + x.k;
      var whyText = STEPWHY[status] + (x.k === 'alert' ? (WHY[s.id] || '') : (note || (rows[0] ? rows[0].k + ': ' + rows[0].v + '.' : x.t)));
      return { whyOpen: st.stepWhy === wkey ? 'true' : 'false', showWhy: st.stepWhy === wkey, why: whyText, whyAria: 'Why is step ' + (idx + 1) + ' marked ' + badge + '?',
        whyClick: function () { self.put({ stepWhy: st.stepWhy === wkey ? '' : wkey }); },
        showLearn: st.learn, learn: LEARN[x.k] || '',
        n: String(idx + 1),''')

rep('''    return {
      lanes: lanes, filters: filters, onKey: keys,''', '''    var TOUR = ['The list on the left holds everything today: one row per trade or idea, in five fixed lanes. Nothing moves by itself.',
      'The shape at the start of a row is its alert tier: square = critical, triangle = action, diamond = needs your decision, circle = info.',
      'Selecting a row opens its case file: the same seven steps, top to bottom, every time. A step that does not apply says N/A.',
      'Press "why?" on any step or chip for the rule behind it. Learn mode adds explanation lines; switch it off for a compact desk.'];
    var tg = st.term && G[st.term] ? G[st.term] : null;
    return {
      learn: st.learn, learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF',
      toggleLearn: function () { self.put({ learn: !st.learn, nudge: false }); }, hideNudge: function () { self.put({ nudge: false }); },
      showNudge: st.learn && st.nudge,
      termShadow: function () { self.put({ term: 'shadow' }); }, closeTerm: function () { self.put({ term: '' }); },
      openGloss: function (e) { if (e && e.preventDefault) e.preventDefault(); self.put({ term: (TERMS[s.id] || ['tiers'])[0] }); },
      hasTerm: Boolean(tg), term: tg ? { title: tg[0], plain: tg[1], inProduct: tg[2], example: tg[3], source: tg[4] } : { title: '', plain: '', inProduct: '', example: '', source: '' },
      rowWhyOpen: st.rowWhy ? 'true' : 'false', rowWhyShown: st.rowWhy, toggleRowWhy: function () { self.put({ rowWhy: !st.rowWhy }); },
      tourOn: st.tour > 0, tourN: String(st.tour), tourText: st.tour > 0 ? TOUR[st.tour - 1] : '', tourNextLabel: st.tour >= 4 ? 'Done' : 'Next',
      startTour: function () { self.put({ tour: 1 }); }, tourNext: function () { self.put({ tour: st.tour >= 4 ? 0 : st.tour + 1 }); }, tourSkip: function () { self.put({ tour: 0 }); },
      lanes: lanes, filters: filters, onKey: keys,''')

rep("      sel: { name: s.name, kind: s.kind, tags: tags,",
    "      sel: { why: WHY[s.id] || '', terms: (TERMS[s.id] || []).map(function (k) { return { label: G[k][0], open: function () { self.put({ term: k }); } }; }), name: s.name, kind: s.kind, tags: tags,")
rep("pick: function () { self.put({ sel: s.id, copied: '' }); } };", "pick: function () { self.put({ sel: s.id, copied: '', rowWhy: false, stepWhy: '' }); } };")
open(p, 'w', encoding='utf-8').write(s)
print('patched')
s = open(p, encoding='utf-8').read()
old = "badge: 'T1 FIRST', rows: [['Result', '+2.0 R net'], ['Exit reason', 'manual after T1'], ['MAE / MFE', '-0.3 R / +2.2 R']] }"
new = "t: 'Outcome and what to learn', badge: 'T1 FIRST', rows: [['Result', '+2.0 R net'], ['Exit reason', 'manual after T1'], ['MAE / MFE', '-0.3 R / +2.2 R'], ['Stop set at entry', 'yes (your stop 72.00)', 'c-ok'], ['Entry inside 09:30-14:45', 'yes · 09:31', 'c-ok'], ['Exit before 15:15', 'yes · 10:12', 'c-ok'], ['Alert vs your entry', 'no MIA alert: personal trade'], ['Rule broken', 'none'], ['To learn', 'Nothing broken. Gave back 0.2 R after T1 (MFE +2.2 R, exit +2.0 R).']], note: 'From your own rules and fills, not advice.' }"
assert old in s
s = s.replace(old, new).replace("{ k: 'out', t: 'Outcome', st: 'done', t: 'Outcome and what to learn'", "{ k: 'out', st: 'done', t: 'Outcome and what to learn'")
open(p, 'w', encoding='utf-8').write(s)
print('review added')
