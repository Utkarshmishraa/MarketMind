import json
from ds_build import page, write, canvas, STD_BOARDS
import gen_teaching
import gen_states

F = 'session-control'
canvas(F, 'Session and Checks Redesign', STD_BOARDS(1000))
CSS = '''
.chk{display:grid;grid-template-columns:96px minmax(0,1fr) auto;gap:10px;align-items:start;border-top:1px solid var(--line);padding:9px 4px;position:relative}
.chk:first-of-type{border-top:0}
.chk b{display:block;font-size:13.5px}
.chk small{display:block;color:var(--mu);font-size:12px}
.chk ul{margin:4px 0 0;padding-left:16px;font-size:12px;color:var(--mu)}
.chk .acts{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.chk .whytext{position:absolute;right:6px;top:34px;width:min(420px,90%);z-index:6;margin:0;box-shadow:0 6px 18px rgba(0,0,0,.45)}
.ctl{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr) minmax(0,1.4fr);gap:10px;border-top:1px solid var(--line);padding:8px 4px;font-size:13px;align-items:start}
.ctl b{font-weight:600}
.ctl small{color:var(--dim);display:block}
textarea,.inp{background:var(--s2);border:1px solid var(--line);color:var(--tx);border-radius:6px;padding:6px 8px;width:100%}
.machine{display:inline-flex;gap:6px;align-items:center;font-weight:700}
@media (max-width:780px){.chk{grid-template-columns:1fr}.chk .acts{justify-content:flex-start}.ctl{grid-template-columns:1fr}}
'''
body = '''<div class="page">
  <header class="strip"><span class="machine"><span class="g g-dec" aria-hidden="true"></span>Live machine</span><span class="pill">set by the environment (MIA_MACHINE_ROLE=live), not a browser setting</span><span class="pill">{{phaseText}}</span>
    <div class="seg" role="group" aria-label="Preview the time"><sc-for list="{{phases}}" as="p" hint-placeholder-count="4"><button type="button" aria-pressed="{{p.pr}}" onClick="{{p.pick}}">{{p.l}}</button></sc-for></div>
    <div class="seg" role="group" aria-label="Preview the ban fetch"><button type="button" aria-pressed="{{banOkP}}" onClick="{{banOk}}">ban fetched</button><button type="button" aria-pressed="{{banFailP}}" onClick="{{banFail}}">ban fetch failed</button></div>
    <span class="pill"><span class="{{passDot}}"></span>{{passText}}</span><div class="spacer"></div>
    <button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <div class="split" style="margin-top:10px;grid-template-columns:minmax(0,7fr) minmax(0,5fr)">
    <section class="card" aria-label="Before you trade"><h3>Before you trade · Thu 08 Oct · live from 06:00<span class="grow"></span><button type="button" class="btn" onClick="{{readAll}}">{{readLabel}}</button></h3>
      <sc-for list="{{checks}}" as="c" hint-placeholder-count="8"><div class="chk"><span class="{{c.tagCls}}">{{c.state}}</span><div><b>{{c.t}}</b><small>{{c.detail}}</small><sc-if value="{{c.hasLines}}" hint-placeholder-val="{{false}}"><ul><sc-for list="{{c.lines}}" as="l" hint-placeholder-count="3"><li>{{l.x}}</li></sc-for></ul></sc-if><sc-if value="{{c.isFail}}" hint-placeholder-val="{{false}}"><small class="c-crit">Today: {{c.cons}}</small><small>Fix: {{c.fix}}</small></sc-if><sc-if value="{{learn}}" hint-placeholder-val="{{false}}"><p class="learnline">{{c.learnTxt}}</p></sc-if></div>
        <div class="acts"><button type="button" class="why" aria-expanded="{{c.whyP}}" onClick="{{c.whyClick}}">why?</button><sc-if value="{{c.hasAct}}" hint-placeholder-val="{{true}}"><button type="button" class="btn" onClick="{{c.act}}">{{c.actLabel}}</button></sc-if></div>
        <sc-if value="{{c.showWhy}}" hint-placeholder-val="{{false}}"><p class="whytext">{{c.why}}</p></sc-if></div></sc-for>
      <sc-if value="{{pasteOpen}}" hint-placeholder-val="{{false}}"><div class="card inset" style="margin-top:8px"><h3>NSE unreachable? Paste the ban list (fallback)</h3><label for="ban" class="note">Paste the text of fo_secban.csv. It must name today's trade date; any other date is refused.</label><textarea id="ban" rows="3">Securities in Ban For Trade Date 07-OCT-2026: NIL</textarea>
        <div class="chips" style="margin-top:6px"><button type="button" class="btn btn-pri" onClick="{{tryPaste}}">Load pasted list</button></div><sc-if value="{{pasteErr}}" hint-placeholder-val="{{false}}"><p class="note c-crit" role="alert">Refused: the text is for trade date 07-OCT-2026, not today (08-OCT-2026).</p></sc-if></div></sc-if>
      <p class="note">While any check fails, the shell shows one quiet line on every page (no sound, no pop-up) until the state clears.</p>
    </section>
    <div class="stack">
      <section class="card" aria-label="Your risk settings today"><h3>Your risk settings today <span class="from">read-only · change in Settings → Rules and limits</span></h3>
        <dl class="kv"><sc-for list="{{risk}}" as="r" hint-placeholder-count="4"><div><dt>{{r.k}}</dt><dd class="{{r.c}}">{{r.v}}</dd></div></sc-for></dl>
        <p class="note">T-400. Nothing here blocks a trade (D-006).</p></section>
      <section class="card" aria-label="Day notes"><h3>Notes for the evening review <span class="from">{{notesCount}}</span></h3>
        <div class="chips"><select class="inp" style="width:auto" aria-label="Category"><option>observation</option><option>rule / mistake</option><option>price</option><option>alert</option><option>ai</option><option>system</option></select><input class="inp" style="width:120px" aria-label="Symbol (optional)" value="NIFTY"></input><input class="inp" style="flex:1;min-width:160px" aria-label="What did you see?" value="Insight PCR stale 3 min at 10:12"></input><button type="button" class="btn" onClick="{{addNote}}">Save note</button></div>
        <ul class="note" style="padding-left:16px"><sc-for list="{{notes}}" as="n" hint-placeholder-count="2"><li><span class="num">{{n.t}} IST</span> · {{n.c}} · {{n.s}} · {{n.x}}</li></sc-for></ul>
        <p class="note">Do not paste passwords or tokens. Liquide screenshots: the "Add screenshot" drawer (crop names and account details first).</p></section>
    </div>
  </div>
  <section class="card" style="margin-top:12px" aria-label="Controls"><h3>Controls <span class="from">all read-only here; each row says what it affects and where it changes</span></h3>
    <div class="ctl" style="color:var(--dim);font-size:11.5px;text-transform:uppercase;letter-spacing:.06em"><span>Setting</span><span>Now</span><span>What it affects · how it changes</span></div>
    <sc-for list="{{ctls}}" as="c" hint-placeholder-count="12"><div class="ctl"><div><b>{{c.n}}</b><small>{{c.why}}</small></div><div><span class="{{c.tag}}">{{c.v}}</span></div><div>{{c.affects}}</div></div></sc-for>
  </section>
  <sc-if value="{{msg}}" hint-placeholder-val="{{false}}"><p class="note c-ok" role="status">{{msgText}}</p></sc-if>
  <div class="foot"><span>DEMO DATA · prototype of T-396 (revised after the trader review)</span><span>Session and checks never changes a mode, an approval or Telegram, and never places orders.</span></div>
</div>'''
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { phase: 'pre', ban: 'ok', why: '', read: '', learn: false, notes: 1, msg: '', paste: false, pasteErr: false }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); };
    var early = st.phase === 'early', closed = st.phase === 'closed';
    var banOk = st.ban === 'ok';
    var C = [
      ['kite', 'Zerodha Kite login', early ? 'FAIL' : 'PASS', early ? 'token expired at 06:00 · log in before 09:00 so today\\'s start-of-day cash can be read' : 'verified by a profile call 08:52 · user ID AB••12 · expires 06:00 tomorrow', [],
        'Kite allows one session per API key; the live machine owns it. Access tokens expire at 06:00 the next day (kite.trade/docs/connect/v3/user/, read 8 Oct 2026).', 'Open Settings', 'prices, fills and positions stop; start-of-day cash → 1R → lots read UNAVAILABLE', 'Settings → Zerodha Kite, step 2 (live PC only)', 'A stored token can be dead; only a call proves it.'],
      ['health', 'Services healthy', 'PASS', 'Orchestrator, Athena, Tracker, Insight data, signal engine: 5/5 ready · 08:46', [], 'Read from each service /health/ready. A FAIL names the service.', 'Re-check', 'data from a down service is never shown as live', 'docs/OPERATIONS.md: marketmind status', 'Services up does not mean data is fresh: see Data health.'],
      ['data', 'Data health', early ? 'UNKNOWN' : 'PASS', early ? 'part of it waits for the open' : 'catalogue, calendar and candles are today\\'s', [['instrument catalogue read 08:30 · lots NIFTY 65, BANKNIFTY 30 · no change since yesterday'], ['holiday list 2026 verified (a year without one fails closed)'], ['previous-session candles synced 07 Oct 20:10'], [early ? 'Kite quote age: n/a before 09:00' : 'Kite quote age 3 s'], [early || st.phase === 'pre' ? 'Insight chain: first snapshot after 09:15 (UNKNOWN until then)' : 'Insight chain snapshot 4 s']].map(function (x) { return x[0]; }),
        'Services can be up with yesterday\\'s data; a lot-size or expiry change, or an unsynced session, silently corrupts levels and sizing.', '', 'levels and sizing may be wrong', 'docs/OPERATIONS.md: marketmind batch rerun', 'UNKNOWN before the open is not a failure.'],
      ['mode', 'SHADOW mode, forwarding OFF', 'PASS', 'SHADOW · Telegram forwarding OFF · no orders', [], 'Safe defaults that change only on the machine, never from a browser.', 'Open the desk', '', '', 'SHADOW records and analyses; nothing is sent or traded.'],
      ['rec', 'Session recorder', early ? 'UNKNOWN' : 'PASS', early ? 'starts at 08:50' : 'writing since 08:50 · last write 09:04:10', [], 'Records the session for the evening review and replay.', 'Re-check', '', '', 'The age is shown as a clock time.'],
      ['ban', 'F&O ban list for today', banOk ? 'PASS' : 'FAIL', banOk ? 'source NSE fo_secban.csv · "Securities in Ban For Trade Date 08-OCT-2026" · fetched 08:05 · 0 names' : 'fetch 08:05 failed (HTTP 503) · 08:40 failed (timeout) · next automatic try 17:30 is for tomorrow', [],
        'mia-ban-list.timer fetches NSE fo_secban.csv at 08:05, 08:40 and 17:30 (market_events.yaml). The file names its trade date; the evening list is for the next day. MWPL is also monitored intraday since 3 Nov 2025 (search-level, UNVERIFIED), so the morning list is "as of the file".', banOk ? '' : 'Retry NSE fetch', 'stock-option ideas read UNAVAILABLE (the ban check fails closed and fo_ban is never overridable); indices are exempt', 'Retry NSE fetch, or "NSE unreachable? Paste" (refuses a wrong date)', 'Indices are exempt from the ban.'],
      ['cal', 'Calendar, expiries and events', 'PASS', 'trading day verified', ['NIFTY weekly Tue 13 Oct (4 trading days, counting today and the expiry day; min_days_to_expiry counts calendar days)', 'BANKNIFTY and stock F&O monthly Tue 27 Oct', 'next weekly Mon 19 Oct (Tue 20 Oct is a holiday; next session after Mon 19 Oct is Wed 21 Oct)', 'events today: none in event_calendar.yaml (updated 07 Oct)'],
        'From market_calendar.json and session_schedule.yaml. On an expiry day this check adds: EXPIRES TODAY · no fresh entry on expiring contracts (min_days_to_expiry 1) · plan exit 15:15 · Zerodha MIS 15:26 · F&O close 15:40.', '', '', '', 'A holiday Tuesday moves the expiry to the previous trading day.'],
      ['risk', 'Start-of-day cash read', early ? 'UNKNOWN' : 'PASS', early ? 'waits for the first margins read at or after 09:00 (T-400 section 4.1)' : 'first margins read 09:02 · today\\'s 1R frozen', [], '1R is frozen for the day from the first margins read at or after 09:00 (T-400).', '', '', '', 'A morning win does not raise the afternoon 1R.']
    ];
    var checks = C.map(function (c) {
      var fail = c[2] === 'FAIL';
      return { t: c[1], state: c[2], tagCls: 'tag ' + (c[2] === 'PASS' ? 't-ok' : c[2] === 'FAIL' ? 't-crit' : 't-mute'), detail: c[3], lines: c[4].map(function (x) { return { x: x }; }), hasLines: c[4].length > 0,
        why: c[5], learnTxt: c[9], isFail: fail, cons: c[7], fix: c[8],
        showWhy: st.why === c[0], whyP: st.why === c[0] ? 'true' : 'false', whyClick: function () { put({ why: st.why === c[0] ? '' : c[0] }); },
        hasAct: Boolean(c[6]) || (c[0] === 'ban' && !banOk), actLabel: c[0] === 'ban' && !banOk ? 'NSE unreachable? Paste' : c[6],
        act: c[0] === 'ban' && !banOk ? function () { put({ paste: true }); } : function () { put({ msg: (c[6] || 'Re-check') + ' requested (read-only; prototype).' }); } };
    });
    var pass = checks.filter(function (c) { return c.state === 'PASS'; }).length;
    var CT = [['Alerts shown per day (display cap)', 'No cap', 'tag t-info', 'Set in Settings (one place). New-idea alerts past the cap fold into one line; alerts about your own trades are never capped.', 'changes in Settings'],
      ['Alerts per session (cap)', 'options 3 · staged ideas 4 · equity 5 per side', 'tag t-act', 'Per-session notification budget (ideas.yaml notifications): ideas past it are tracked but never shown. You should know ideas can be withheld; the desk shows "N tracked, not shown".', 'read-only on purpose'],
      ['Signal engine', 'observe-only · running', 'tag t-info', 'Collects and observes signals; never forwards.', 'read-only on purpose'],
      ['Alert forwarding (Telegram)', 'OFF', 'tag t-info', 'Nothing leaves this PC.', 'read-only on purpose'],
      ['Trading mode', 'SHADOW', 'tag t-info', 'Calculates and sends nothing. Never places orders in any mode.', 'environment only'],
      ['Replay / TEST mode', 'off · opens in Live', 'tag t-info', 'TEST data is never approvable.', 'no safe write endpoint'],
      ['Personal trade alerts', 'ON', 'tag t-info', 'Stop near, stop reached, early exit, plan exit, daily budget (T-400 H1-H7).', 'no safe write endpoint'],
      ['Session recorder', 'starts 08:50', 'tag t-info', 'Records the session for review and replay.', 'automatic'],
      ['Batch jobs', '11 jobs · last night green · backtest cache age 1 session', 'tag t-ok', 'History, backtest, scoreboard and the session bundle after the close. System → Batch jobs.', 'read-only'],
      ['Study schedule', 'evening study 18:30', 'tag t-info', 'The evening study and its report (batches.yaml).', 'read-only'],
      ['LAN / phone access', 'ON · read-only until HTTPS', 'tag t-info', 'Phones are read-only until HTTPS is set up; after that, writes are allowed, except credentials and account data, which the gateway always refuses (T-397).', 'read-only'],
      ['Phone / remote changes', 'refused over HTTP', 'tag t-info', 'Remote writes get HTTP 403 while phone read-only mode is on and the connection is plain HTTP.', 'read-only'],
      ['Learn mode default', 'per browser', 'tag t-info', 'Offered at 09:15 if on; never switched automatically.', 'per browser'],
      ['AI analysis (AIAD)', 'local Qwen · cloud CLIs off on this PC', 'tag t-info', 'AI explains evidence; it never approves, sizes or executes a trade.', 'read-only']];
    var PH = { early: 'EARLY 08:45 · checks live from 06:00 · pre-open 09:00', pre: 'PRE-OPEN 09:07 · opens 09:15', in: 'IN SESSION 11:42 · checks done', closed: 'CLOSED · checks for tomorrow go live at 06:00' };
    var risk = early ? [['Base for 1R', 'UNKNOWN until the first margins read at or after 09:00', 'c-act'], ['1R', 'UNKNOWN (no base yet)', 'c-act'], ['Daily budget', '3 R · UNKNOWN until 1R is known', 'c-act'], ['Capital cap', '4% of the base']]
      : [['Base for 1R', '₹3,00,000 = lower of Kite opening balance ₹3,42,500 (collateral relation UNVERIFIED) and your cap ₹3,00,000 · binding: your cap', ''], ['1R', '₹6,000 = your 2% (recommended 0.5-1%)', ''], ['Daily budget', '3 R = ₹18,000 · used ₹0 = realised net loss + loss if every stop fills, from entry, charges included', ''], ['Capital cap', '4% = ₹12,000 per trade', '']];
    return {
      phaseText: PH[st.phase], phases: [['early', '08:45'], ['pre', '09:07'], ['in', '11:42'], ['closed', 'closed']].map(function (p) { return { l: p[1], pr: st.phase === p[0] ? 'true' : 'false', pick: function () { put({ phase: p[0] }); } }; }),
      banOkP: banOk ? 'true' : 'false', banFailP: banOk ? 'false' : 'true', banOk: function () { put({ ban: 'ok', paste: false }); }, banFail: function () { put({ ban: 'fail' }); },
      passText: pass + '/' + checks.length + ' checks pass', passDot: pass === checks.length ? 'dot' : 'dot bad',
      checks: checks, readAll: function () { put({ read: '09:07' }); }, readLabel: st.read ? 'You read the checks · ' + st.read : 'I read the checks',
      pasteOpen: st.paste && !banOk, tryPaste: function () { put({ pasteErr: true }); }, pasteErr: st.pasteErr,
      risk: risk.map(function (r) { return { k: r[0], v: r[1], c: r[2] || '' }; }),
      msg: Boolean(st.msg), msgText: st.msg, learn: st.learn, learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      notesCount: st.notes + ' today',
      notes: [['09:05', 'system', '—', 'Recorder started 08:50'], ['10:12', 'price', 'NIFTY', 'Insight PCR stale 3 min at 10:12']].slice(0, st.notes).map(function (n) { return { t: n[0], c: n[1], s: n[2], x: n[3] }; }),
      addNote: function () { put({ notes: 2, msg: 'Note saved 11:42 IST.' }); },
      ctls: CT.map(function (c) { return { n: c[0], v: c[1], tag: c[2], affects: c[3], why: c[4] }; })
    };
  }
}'''
write(F, 'Main.dc.html', page('Session and checks', body, script, 1440, 1000, CSS))

pbody = '''<div class="app"><header class="ptop"><b>Session and checks</b><div class="chips" style="margin-top:6px"><span class="pill">Live machine</span><span class="pill">PRE-OPEN 09:07</span><span class="pill"><span class="dot"></span>8/8 pass</span><span class="pill ro">Read-only</span><span class="pill demo">DEMO</span></div></header>
  <div class="plist"><sc-for list="{{rows}}" as="r" hint-placeholder-count="8"><div class="pcard"><div style="display:flex;justify-content:space-between;gap:8px"><b>{{r.t}}</b><span class="{{r.cls}}">{{r.s}}</span></div><div class="note">{{r.d}}</div></div></sc-for>
  <div class="empty">No rupee figures over the Wi-Fi. Ban-list fallback, notes and settings are on the desk PC.</div></div><div class="pfoot">DEMO DATA</div></div>'''
pscript = '''class Component extends DCLogic {
  renderVals() {
    var R = [['Kite login', 'PASS', 'verified 08:52 · expires 06:00 tomorrow'], ['Services', 'PASS', '5/5 ready'], ['Data health', 'PASS', 'catalogue, calendar, candles today'], ['SHADOW, forwarding OFF', 'PASS', 'no orders'], ['Recorder', 'PASS', 'last write 09:04:10'], ['F&O ban list', 'PASS', 'NSE file for 08-OCT-2026 · 0 names'], ['Calendar and expiries', 'PASS', 'NIFTY Tue 13 Oct · monthly Tue 27 Oct'], ['Start-of-day cash', 'PASS', 'read 09:02']];
    return { rows: R.map(function (r) { return { t: r[0], s: r[1], cls: 'tag ' + (r[1] === 'PASS' ? 't-ok' : 't-crit'), d: r[2] }; }) };
  }
}'''
write(F, 'Phone.dc.html', page('Session phone', pbody, pscript, 390, 844))

gen_states.write(F, {
    'title': 'Session states', 'h1': 'Session and checks: states', 'intro': 'The routine is live from 06:00 on a trading day (the Kite token dies at 06:00). Each check reads the system with its time; UNKNOWN before the open is not a failure; blocks load independently.',
    'lanes_title': 'Checklist lifecycle',
    'lanes': [['Each check', 'read from the system, never typed', True, [['UNKNOWN', 'not readable yet (e.g. before 09:00)', 'end'], ['PASS', 'with the time read', 'ok'], ['FAIL', 'consequence for today + fix path; one quiet line on every page', 'crit'], ['READ BY YOU', 'one "I read the checks" with the time; changes nothing', 'dec']]],
              ['Ban list', 'mia-ban-list.timer 08:05 / 08:40 / 17:30', True, [['FETCHED', 'NSE fo_secban.csv with its trade date', 'ok'], ['FETCH FAILED', 'each attempt and error; Retry NSE fetch', 'crit'], ['PASTED (fallback)', 'refused unless the text names today\'s trade date', 'act']]]],
    'tiles_title': 'States',
    'tiles': [['Kite expired', 'FAIL', 't-crit', 'Kite token expired 06:00', 'red', 'Log in before 09:00 so the start-of-day cash can be read; until then 1R is UNKNOWN.', 'kite.trade/docs/connect/v3/user/ (read 8 Oct 2026).'],
              ['Ban fetch failed', 'FAIL', 't-crit', '08:05 HTTP 503 · 08:40 timeout', 'red', 'Stock-option ideas read UNAVAILABLE (fo_ban never overridable); indices exempt. Retry, or paste the file text for today.', 'market_events.yaml nse_fo_ban.'],
              ['Wrong-date paste', 'REFUSED', 't-act', 'text for 07-OCT-2026', 'amber', 'The fallback refuses a list whose trade date is not today.', ''],
              ['Data health before the open', 'UNKNOWN', 't-mute', 'Insight first snapshot after 09:15', 'grey', 'Not a failure; it turns PASS after the first snapshot.', ''],
              ['Development PC', 'N/A', 't-act', 'Development PC: never log in here', 'amber', 'The Kite check reads N/A; logging in here would log the live machine out.', 'CLAUDE.md.'],
              ['Athena /session returns 500', 'UNAVAILABLE', 't-crit', 'Notes unavailable', 'red', 'Only the notes block fails; checks and controls still load.', 'BOARD T-385.'],
              ['Holiday', 'HOLIDAY', 't-mute', 'Tue 20 Oct · next session Wed 21 Oct', 'grey', 'No checks run; the calendar check says why.', 'market_calendar.json.'],
              ['Phone', 'READ-ONLY', 't-info', 'Read-only (LAN)', 'blue', 'Check states only; no rupee figures and no write controls.', 'T-381; T-400 review M6.']]})

gen_teaching.write(F, {
    'title': 'Session teaching', 'h1': 'Session and checks: teaching the user',
    'intro': 'The morning routine teaches why each check exists and what breaks without it: a dead Kite token, a missing ban list, stale data, an unread start-of-day cash. Every explanation comes from the product\'s config and Kite\'s or NSE\'s own documents.',
    'why': {'chip': 'FAIL', 'chipCls': 'chip t-act', 'text': 'The NSE ban file could not be fetched at 08:05 or 08:40, so the ban check for stock ideas fails closed (fo_ban is never overridable). Indices are exempt.'},
    'gl0': {'pre': 'F&O', 'term': 'ban period', 'post': '· 0 names today', 'plain': 'A stock enters the ban when its open interest crosses 95% of the market-wide position limit; no fresh F&O positions until it falls below 80%.', 'source': 'SEBI framework (R-61, search-level)'},
    'review': [['09:07', 'you read the checks'], ['Ban list', 'NSE file for 08-OCT-2026 · 0 names', 'ok'], ['Start-of-day cash', 'read 09:02 · 1R ₹6,000', 'ok'], ['Data health', 'catalogue 08:30 · candles synced', 'ok'], ['Reading', 'all checks read before the open']],
    'cmp': {'title': 'Start-of-day cash', 'rows': [['Base for 1R', '₹3,00,000 (your cap binds)'], ['1R', '₹6,000 = your 2%'], ['Daily budget', '3 R = ₹18,000']],
            'learn': '1R is frozen from the first margins read at or after 09:00, so a morning win does not raise the afternoon 1R and a loss is not counted twice.', 'look': 'which figure binds: the Kite balance or your cap.'},
    'glossary': [
        ['Ban period / MWPL', 'Market-wide position limit: the open-interest ceiling for a stock\'s derivatives.', 'Banned stocks fail the fo_ban check (never overridable); indices are exempt; the morning list is "as of the file".', 'risk.yaml; market_events.yaml'],
        ['Kite token expiry', 'The access token expires at 06:00 the next day.', 'From 06:00 the first job is to log in on the live PC.', 'kite.trade/docs/connect/v3/user/'],
        ['Start-of-day cash', 'The Kite opening balance read at or after 09:00.', 'Base for 1R = the lower of it and your cap; frozen for the day (T-400).', 'T-400 section 4.1'],
        ['Data freshness', 'Whether today\'s instruments, calendar and candles are loaded.', 'Services can be up with yesterday\'s data; Data health checks the data itself.', 'T-396'],
        ['Read-only on purpose', 'A setting that changes only on the machine, never from a browser.', 'Safe defaults: SHADOW, forwarding OFF, observe-only engine.', 'CLAUDE.md'],
        ['Profile call', 'A real API call to Kite that proves the token works.', 'A stored token can be dead; the check uses the call, not the stored state.', 'T-396'],
        ['Expiry holiday shift', 'An expiry on a holiday moves to the previous trading day.', 'Tue 20 Oct 2026 is a holiday: that weekly expires Mon 19 Oct; the next session after it is Wed 21 Oct.', 'NSE/FAOP/68747; market_calendar.json'],
    ],
    'tour': [['Machine', 'Live machine or development PC, from the environment.'], ['Checks', 'Eight checks read from the system; FAIL says what stops today and how to fix it.'], ['Ban list', 'Fetched from NSE automatically; paste is a fallback that refuses a wrong date.'], ['Risk settings', 'Today\'s base and 1R, with which figure binds.']],
})
