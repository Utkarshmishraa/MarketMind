"""T-403 Secondary pages canvas (one artboard per page + Mapping + Phone). Revised 8 Oct 2026 for
docs/reviews/2026-10/ux-T-403-review.md. Run from this folder: python secondary_pages.py.
Facts that exist in the repo are READ here, never typed: the system links (system_controller.py SYSTEM_LINKS), the
batch jobs and their times (core/config/batches.yaml + session_schedule.yaml close), the systemd timers, the active
branch (CLAUDE.md) and the change freeze (docs/PROCESS.md). Statuses, latencies and run results are DEMO data."""
import ast
import glob
import json
import os
import re

import yaml

import ds_build
from ds_build import page, write, canvas

_TOOLS = os.path.dirname(os.path.abspath(__file__))
_CANVASES = os.path.dirname(_TOOLS)
REPO = os.path.dirname(os.path.dirname(os.path.dirname(_CANVASES)))
ds_build.ROOT = _CANVASES   # write into canvases/<folder>/project


def rd(*p):
    return open(os.path.join(REPO, *p), encoding='utf-8').read()


# ---- facts from the repo -------------------------------------------------------------------------------------------
_sc = rd('core', 'athena', 'app', 'ai', 'src', 'controllers', 'system_controller.py')
_m = re.search(r'^SYSTEM_LINKS = (\[.*?^\])', _sc, re.S | re.M)
SYSTEM_LINKS = ast.literal_eval(_m.group(1))            # (group, name, url, probe, description)

_closes = set(re.findall(r'CM_NONCAS:\s*\n(?:\s+\w+:.*\n)*?\s+official_close_known_at:\s*"(\d\d:\d\d)"', rd('core', 'config', 'session_schedule.yaml')))
assert len(_closes) == 1, _closes
CLOSE = _closes.pop()
BATCH = yaml.safe_load(rd('core', 'config', 'batches.yaml'))
_adv = re.search(r'^ADVISORY_BATCH_JOBS="([^"]*)"', rd('deploy', 'ops.conf'), re.M).group(1).split(',')


def plus(hhmm, minutes):
    h, m = map(int, hhmm.split(':'))
    t = h * 60 + m + minutes
    return '%02d:%02d' % (t // 60, t % 60)


JOBS = []
for j in BATCH['jobs']:
    s = j.get('schedule', {})
    due = plus(CLOSE, s['after_close_minutes']) if 'after_close_minutes' in s else s.get('at_ist', '?')
    basis = ('close %s + %d min' % (CLOSE, s['after_close_minutes'])) if 'after_close_minutes' in s else 'fixed time'
    JOBS.append({'n': j['name'], 'due': due, 'basis': basis, 'to': j.get('timeout_seconds'), 'kh': bool(j.get('kite_heavy')),
                 'adv': j['name'] in _adv, 'mod': j.get('module', '')})
JOBS.sort(key=lambda x: x['due'])

TIMERS = []
for f in sorted(glob.glob(os.path.join(REPO, 'deploy', 'systemd', '*.timer')) + glob.glob(os.path.join(REPO, 'core', 'deploy', 'systemd', '*.timer'))):
    txt = open(f, encoding='utf-8').read()
    cal = [c.replace(' Asia/Kolkata', '') for c in re.findall(r'^OnCalendar=(.*)$', txt, re.M)]
    other = re.findall(r'^(OnUnitActiveSec|OnBootSec)=(.*)$', txt, re.M)
    desc = re.search(r'^Description=(.*)$', txt, re.M).group(1)
    TIMERS.append([os.path.basename(f), '; '.join(cal) or ', '.join('%s %s' % o for o in other), desc])
RUNNER = next(t for t in TIMERS if t[0] == 'mia-batches.timer')

BRANCH = re.search(r'\*\*Active branch\*\*[^`]*`([^`]+)`', rd('CLAUDE.md')).group(1)
_proc = rd('docs', 'PROCESS.md')
FREEZE = re.search(r'\| (\d\d:\d\d) - (\d\d:\d\d) \| \*\*Frozen', _proc).groups()
RELEASE = re.search(r'\| (\d\d:\d\d) - (\d\d:\d\d) \| \*\*Release window', _proc).groups()

# ---- artboards -------------------------------------------------------------------------------------------------------
names = ['SystemLinks', 'BatchJobs', 'Development', 'Audit', 'Ledger', 'UxDesigns', 'Fno', 'Signals', 'Analysis', 'Chat', 'Mapping']
titles = ['System links', 'Batch jobs', 'Development', 'Audit', 'Ledger maintenance', 'UX designs', 'F&O (route)', 'Signals (route)', 'Analysis (route)', 'Chat (route)', 'Mapping: nothing dropped']
H = 1300
boards = [(n + '.dc.html', (i % 2) * 1520, (i // 2) * (H + 100), 1440, H, t, True, False) for i, (n, t) in enumerate(zip(names, titles))]
boards.append(('Phone.dc.html', 3040, 0, 390, 844, 'Phone (LAN, read-only)', True, False))
canvas(F := 'secondary-pages', 'Secondary Pages Redesign', boards)

CSS = '''
.teach{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:8px 14px}
.teach .tw{display:flex;flex-wrap:wrap;align-items:center;gap:6px}
.teach .whytext{flex-basis:100%;margin:2px 0 4px}
.toolbar{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin-top:10px}
.toolbar input{background:var(--s2);border-radius:6px;padding:5px 9px;min-height:32px;width:220px}
.glyph{font-family:"IBM Plex Mono",monospace;margin-right:4px}
.dlg{position:fixed;inset:0;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;z-index:30}
.dlg section{background:var(--s1);border:1px solid var(--line2);border-radius:10px;padding:14px;width:min(720px,94%);display:flex;flex-direction:column;gap:8px}
.dlg pre{white-space:pre-wrap;background:var(--s2);border:1px solid var(--line);border-radius:6px;padding:8px;font-size:12px;margin:0}
.lanrule{font-size:12px;color:var(--dec)}
'''
HEAD = '''<header class="strip"><b>{title}</b><span class="pill">{sub}</span><div class="spacer"></div><span class="pill ro">{lan}</span><span class="pill demo">DEMO DATA</span></header>'''
TEACH_HTML = '''<section class="card" style="margin-top:12px"><h3>What the words on this page mean <span class="from">"why?" opens the rule behind the word, with its source</span></h3><div class="teach"><sc-for list="{{teach}}" as="t" hint-placeholder-count="4"><div class="tw"><span class="{{t.tc}}">{{t.w}}</span><button type="button" class="why" aria-expanded="{{t.exp}}" onClick="{{t.tog}}">why?</button><sc-if value="{{t.open}}" hint-placeholder-val="{{false}}"><p class="whytext">{{t.tx}} <span class="from">Source: {{t.src}}</span></p></sc-if></div></sc-for></div></section>'''
WRAP = '''class Component extends DCLogic {
  constructor(p) { super(p); this.state = Object.assign({ why: -1 }, __INIT__); }
  renderVals() { var self = this, st = this.state, put = function (p) { self.setState(p); };
    var V = (function () { __BODY__ })(); var T = __TEACH__;
    V.teach = T.map(function (t, i) { return { w: t[0], tc: 'tag ' + t[1], tx: t[2], src: t[3], open: st.why === i, exp: st.why === i ? 'true' : 'false', tog: function () { put({ why: st.why === i ? -1 : i }); } }; });
    return V; } }'''


def art(name, title, sub, lan, inner, body_js='return {};', init=None, teach=(), height=H):
    html = '<div class="page">' + HEAD.format(title=title, sub=sub, lan=lan) + inner + (TEACH_HTML if teach else '') + \
        '<div class="foot"><span>DEMO DATA · prototype of T-403 (revised after the 8 Oct review)</span><span>Decision support only; nothing here places an order.</span></div></div>'
    script = WRAP.replace('__INIT__', json.dumps(init or {})).replace('__BODY__', body_js).replace('__TEACH__', json.dumps(list(teach), ensure_ascii=False))
    write(F, name + '.dc.html', page(title, html, script, 1440, height, CSS))


LAN_RULE = 'LAN: read-only · refused by the server on HTTP and HTTPS'

# 1 System links: every link from SYSTEM_LINKS, plus Telegram :8003 (Orchestrator health bar) and Signal engine (no probe).
DEMO_STATUS = {'Insight data API (Kite)': ['DEGRADED', '503', '1,812 ms'], 'AIAD API': ['UP', '401', '9 ms'], 'Insight original (compare)': ['DOWN', '—', '—']}
SL = []
for g, n, u, p, d in SYSTEM_LINKS:
    st, code, ms = DEMO_STATUS.get(n, ['UP', '200', '%d ms' % (20 + (len(n) * 7) % 60)])
    lan = 'gateway link on the LAN' if ':3000/' in u else 'this PC only'
    SL.append([g, n, st, code, ms, d, u.replace('http://127.0.0.1', ''), lan])
SL.append(['MIA', 'Telegram bot', 'UP', '200', '31 ms', 'Telegram forwarding service (forwarding stays OFF by default); from the Orchestrator health bar', ':8003/health', 'this PC only'])
SL.append(['MIA', 'Signal engine', 'NO PROBE', '—', '—', 'Observe-only collector. No health probe exists today (proposed T-403.8)', '—', 'this PC only'])
art('SystemLinks', 'System links', 'one health view for the whole app · checked 11:42:05 IST', 'LAN: links via the gateway or "this PC only"',
    '''<div class="toolbar"><div class="chips" role="group" aria-label="Filter"><sc-for list="{{fs}}" as="f" hint-placeholder-count="6"><button type="button" class="chip" aria-pressed="{{f.p}}" onClick="{{f.pick}}">{{f.l}}</button></sc-for></div><div class="spacer"></div><button type="button" class="btn">Check again</button><span class="note" style="margin:0">checks every 30 s while the tab is visible; paused while hidden</span></div>
    <div class="grid3" style="margin-top:10px"><sc-for list="{{cards}}" as="c" hint-placeholder-count="12"><div class="card"><h3><span class="{{c.tc}}">{{c.s}}</span><span class="from">{{c.code}}</span><span class="grow"></span><span class="from">{{c.g}}</span></h3><b>{{c.n}}</b><div class="note">{{c.d}}</div><div class="note mono">{{c.path}} · {{c.ms}}</div><div class="note">{{c.lan}}</div></div></sc-for></div>
    <p class="note">''' + str(len(SYSTEM_LINKS)) + ''' links read from system_controller.py SYSTEM_LINKS, plus Telegram (:8003, from the Orchestrator health bar) and Signal engine. Over the LAN no 127.0.0.1 link is rendered: MIA pages use the gateway address, everything else says "this PC only".</p>''',
    '''var S = ''' + json.dumps(SL, ensure_ascii=False) + ''';
      return { fs: [['all', 'All'], ['bad', 'Needs attention'], ['MIA', 'MIA'], ['MIA APIs', 'MIA APIs'], ['AIAD', 'AIAD'], ['Local AI', 'Local AI']].map(function (f) { return { l: f[1], p: st.f === f[0] ? 'true' : 'false', pick: function () { put({ f: f[0] }); } }; }),
        cards: S.filter(function (s) { return st.f === 'all' || (st.f === 'bad' && s[2] !== 'UP') || s[0] === st.f; }).map(function (s) { return { g: s[0], n: s[1], s: s[2], code: s[3] === '—' ? '' : 'HTTP ' + s[3], tc: 'tag ' + (s[2] === 'UP' ? 't-ok' : s[2] === 'DEGRADED' ? 't-act' : s[2] === 'DOWN' ? 't-crit' : 't-mute'), ms: s[4], d: s[5], path: s[6], lan: s[7] }; }) };''',
    {'f': 'all'},
    [['UP', 't-ok', 'The probe answered with HTTP below 400, or 401/403 (running, needs a token, e.g. the AIAD API). It says nothing about speed or data freshness.', 'system_controller.py check()'],
     ['DEGRADED', 't-act', 'The probe answered with HTTP 400 or higher (other than 401/403). It does NOT mean slow: latency is shown separately.', 'system_controller.py check()'],
     ['DOWN', 't-crit', 'No HTTP answer within 3 seconds (connection refused or timed out).', 'system_controller.py check() timeout=3.0'],
     ['NO PROBE', 't-mute', 'No health check exists for this service, so no status is claimed.', 'proposed T-403.8']])

# 2 Batch jobs: every job of batches.yaml with its time from the config, plus the daily decision report and the timers.
DEMO_RUN = {'market_events': ['FAILED', '1 retry', 'HTTP 503 from the NSE corporate events endpoint']}
BJ = []
for j in JOBS:
    stt, dur, err = DEMO_RUN.get(j['n'], ['SUCCESS', '%d min' % (2 + len(j['n']) % 9), ''])
    BJ.append({'n': j['n'], 'owner': 'MIA batch scheduler', 'due': j['due'] + ' IST', 'basis': j['basis'], 'to': '%d min' % (j['to'] // 60) if j['to'] else '—', 'kh': j['kh'], 'adv': j['adv'],
               'st': stt, 'dur': dur, 'err': err, 'mod': j['mod'], 'href': '/batches?job=' + j['n']})
BJ.append({'n': 'Daily decision report', 'owner': 'Orchestrator', 'due': 'after each session', 'basis': 'Orchestrator /batch/daily', 'to': '—', 'kh': False, 'adv': False, 'st': 'REPORTS_AVAILABLE', 'dur': '—', 'err': '', 'mod': 'orchestrator', 'href': '/orchestrator'})
brun = next(j for j in JOBS if j['n'] == 'backtest_run')
bcert = next((j for j in JOBS if j['n'] == 'backtest_certify'), None)
overlap = 'backtest_run starts %s and may run to %s (limit %d min)' % (brun['due'], plus(brun['due'], brun['to'] // 60), brun['to'] // 60)
if bcert:
    overlap += '; backtest_certify starts %s (limit %d min)' % (bcert['due'], bcert['to'] // 60)
art('BatchJobs', 'Batch jobs', 'incidents first; healthy jobs need no action · observed 11:42 IST', LAN_RULE,
    '''<div class="banner warn"><strong>WARNING</strong><span class="grow">market_events FAILED after 1 retry (HTTP 503). It is an advisory job (deploy/ops.conf ADVISORY_BATCH_JOBS), so this is a warning, not an incident.</span></div>
    <div class="banner info"><strong>RELEASE WINDOW ''' + RELEASE[0] + '-' + RELEASE[1] + '''</strong><span class="grow">''' + overlap + '''. If a job is running, a release now interrupts it: the page says "job running: a release now interrupts it".</span></div>
    <div class="split" style="margin-top:10px"><section class="card" style="padding:0"><div class="lanehead"><span>Jobs · times from batches.yaml</span><span>''' + str(len(JOBS)) + ''' jobs + daily report</span></div><sc-for list="{{jobs}}" as="j" hint-placeholder-count="12"><button type="button" class="{{j.cls}}" onClick="{{j.pick}}"><span class="{{j.g}}"></span><span class="r-main"><span class="r-name">{{j.n}}</span><span class="r-sub">due {{j.due}} · {{j.dur}}</span></span><span class="r-side"><span class="{{j.tc}}">{{j.st}}</span></span></button></sc-for></section>
      <div class="stack"><section class="card"><h3>{{sel.n}} <span class="{{sel.tc}}">{{sel.st}}</span><span class="grow"></span><a class="btn" href="#workspace">Open workspace ↗</a></h3>
        <dl class="kv"><div><dt>Owner</dt><dd>{{sel.owner}}</dd></div><div><dt>Due</dt><dd>{{sel.due}} ({{sel.basis}})</dd></div><div><dt>Runner timer</dt><dd>''' + RUNNER[1] + '''</dd></div><div><dt>Last run</dt><dd>08 Oct · {{sel.st}}</dd></div><div><dt>Duration</dt><dd>{{sel.dur}}</dd></div><div><dt>Time limit</dt><dd>{{sel.to}}</dd></div><div><dt>Kite-heavy</dt><dd>{{sel.kh}}</dd></div><div><dt>Failure counts as</dt><dd>{{sel.sev}}</dd></div></dl>
        <sc-if value="{{sel.hasErr}}" hint-placeholder-val="{{false}}"><p class="banner warn" style="margin-top:8px">Error: {{sel.err}}</p></sc-if>
        <details style="margin-top:8px"><summary class="note">Latest result (JSON)</summary><pre class="note">{ "ok": true }</pre></details><details><summary class="note">Recorded runs · 5</summary><p class="note">One line per run: time, status, attempts, exit code.</p></details>
        <p class="note">Counts are not win rates, net P&amp;L or verified strategy accuracy. No job rerun or broker request is triggered by this page. The ban-list loader moved to Session and checks (T-396).</p></section>
      <section class="card"><h3>Other timers (systemd) <span class="from">read from deploy/systemd/*.timer</span></h3><table class="tbl"><thead><tr><th>Timer</th><th>When (IST)</th><th>What</th></tr></thead><tbody><sc-for list="{{timers}}" as="t" hint-placeholder-count="10"><tr><td class="mono">{{t.f}}</td><td class="mono">{{t.c}}</td><td>{{t.d}}</td></tr></sc-for></tbody></table></section></div></div>''',
    '''var B = ''' + json.dumps(BJ, ensure_ascii=False) + ''', TM = ''' + json.dumps(TIMERS, ensure_ascii=False) + ''', s = B[st.sel];
      var tc = function (x) { return 'tag ' + (x === 'SUCCESS' || x === 'REPORTS_AVAILABLE' ? 't-ok' : x === 'DEFERRED' || x === 'SKIPPED' ? 't-mute' : 't-act'); };
      return { jobs: B.map(function (b, i) { return { n: b.n, due: b.due, dur: b.dur, st: b.st, tc: tc(b.st), g: b.st === 'FAILED' ? 'g g-act' : 'g g-info', cls: 'row' + (st.sel === i ? ' is-sel' : ''), pick: function () { put({ sel: i }); } }; }),
        sel: { n: s.n, st: s.st, tc: tc(s.st), owner: s.owner, due: s.due, basis: s.basis, dur: s.dur, to: s.to, kh: s.kh ? 'yes: DEFERRED while the live session is open (09:15 to the F&O close)' : 'no', sev: s.adv ? 'WARNING (advisory job)' : 'INCIDENT', hasErr: Boolean(s.err), err: s.err },
        timers: TM.map(function (t) { return { f: t[0], c: t[1], d: t[2] }; }) };''',
    {'sel': 0},
    [['SUCCESS', 't-ok', 'The job exited 0 and reported its output (require_output).', 'batch_scheduler/result.py'],
     ['FAILED / TIMEOUT', 't-act', 'Non-zero exit, missing output, or killed at timeout_seconds. An INCIDENT, unless the job is advisory (then a WARNING).', 'batch_scheduler/runner.py; deploy/ops.conf ADVISORY_BATCH_JOBS'],
     ['DEFERRED', 't-mute', 'A kite_heavy job that could not run inside the live-session window (09:15 to the F&O close). Not final, not an incident; retried after the close.', 'batches.yaml kite_heavy; runner.py R-095'],
     ['SKIPPED', 't-mute', 'Not due for this session (for example not a trading day).', 'batch_scheduler/runner.py']])

# 3 Development
HANDOFF = ('Work in C:\\DONOTDELETE\\MarketMind on branch ' + BRANCH + '. Read CLAUDE.md, docs/CURRENT_STATE.md, docs/AGENT_GUIDE.md and docs/BOARD.md.\\n'
           'Task {id}: {t}\\nOwner: {o}; reviewer: Claude.\\nScope/acceptance: {sc}\\nCurrent status: {s} (reported, not verified)\\n'
           'Change freeze ' + FREEZE[0] + '-' + FREEZE[1] + ' IST on trading days; release window ' + RELEASE[0] + '-' + RELEASE[1] + ' (docs/PROCESS.md). DONE needs the user on the live machine (R-086).')
DEV = [['T-389', 'Orchestrator desk redesign', 'Claude', 'IN REVIEW', 'TASK'], ['T-391', 'Personal trades redesign', 'Claude', 'IN REVIEW', 'TASK'], ['T-400', 'Risk and sizing', 'Claude', 'IN PROGRESS', 'TASK'],
       ['T-376', 'Personal tracking audit', 'Codex', 'TODO', 'TASK'], ['T-396', 'NSE ban CSV fetch', 'Claude', 'READY TO DEPLOY', 'TASK'], ['T-267', 'End-to-end latency', 'Claude', 'BLOCKED', 'TASK'],
       ['T-273', 'Live verification', 'User', 'DONE', 'TASK'], ['F7-04', 'Board counts differ from the UI', 'Claude', 'IN REVIEW', 'FINDING'], ['R-086', 'DONE needs the user', 'User', 'RULE', 'REQUIREMENT'], ['T-999', 'Row with an unknown stage word', 'Codex', 'UNKNOWN', 'TASK']]
art('Development', 'Development board', 'read-only view of docs/BOARD.md · saved 08 Oct 14:02 IST', 'this PC only (server refuses LAN reads)',
    '''<div class="toolbar"><span class="note" style="margin:0">Owner</span><div class="chips" role="group" aria-label="Owner"><sc-for list="{{owners}}" as="s" hint-placeholder-count="4"><button type="button" class="chip" aria-pressed="{{s.p}}" onClick="{{s.pick}}">{{s.l}}</button></sc-for></div>
      <span class="note" style="margin:0">Show</span><div class="chips" role="group" aria-label="Show"><sc-for list="{{cats}}" as="s" hint-placeholder-count="4"><button type="button" class="chip" aria-pressed="{{s.p}}" onClick="{{s.pick}}">{{s.l}}</button></sc-for></div>
      <input type="search" placeholder="Search id, title, scope" aria-label="Search"></input><div class="spacer"></div><button type="button" class="btn">Refresh board</button></div>
    <div class="chips" role="group" aria-label="Stage" style="margin-top:8px"><sc-for list="{{stages}}" as="s" hint-placeholder-count="8"><button type="button" class="chip" aria-pressed="{{s.p}}" onClick="{{s.pick}}">{{s.l}} {{s.c}}</button></sc-for></div>
    <div class="grid3" style="margin-top:10px"><sc-for list="{{tix}}" as="t" hint-placeholder-count="9"><button type="button" class="card" style="text-align:left;cursor:pointer" onClick="{{t.open}}"><h3>{{t.id}} <span class="{{t.tc}}">{{t.lab}}</span></h3><b style="font-size:13.5px">{{t.t}}</b><div class="note">owner {{t.o}} · "reported", not verified</div></button></sc-for></div>
    <section class="card" style="margin-top:12px"><h3>Standing rules and superseded rows <span class="from">reference, not tasks</span></h3><p class="note" style="margin:0">R-086 DONE needs the user's acceptance on the live machine · D-004 market rules from primary sources · ...</p></section>
    <p class="note">Counts come from scripts/board_summary.py, so they match the board (fixes F7-04). Review or deployment pending is not complete. Source docs/BOARD.md · checks every 30 s while visible.</p>
    <sc-if value="{{dlg}}" hint-placeholder-val="{{false}}"><div class="dlg" role="dialog" aria-modal="true" aria-label="Ticket"><section><h3 style="margin:0">{{d.id}} · {{d.t}} <span class="{{d.tc}}">{{d.lab}}</span></h3><dl class="kv"><div><dt>Owner</dt><dd>{{d.o}}</dd></div><div><dt>Reviewer</dt><dd>Claude</dd></div><div><dt>Stage</dt><dd>{{d.lab}}</dd></div></dl>
      <p class="note" style="margin:0">Agent handoff (branch from CLAUDE.md, freeze from docs/PROCESS.md, generated, not typed):</p><pre>{{d.handoff}}</pre>
      <div class="chips"><button type="button" class="btn btn-pri">Copy agent handoff</button><button type="button" class="btn" onClick="{{closeDlg}}">Close (Esc)</button></div></section></div></sc-if>''',
    '''var T = ''' + json.dumps(DEV) + ''', HO = ''' + json.dumps(HANDOFF) + ''';
      var LAB = { 'TODO': 'To do', 'IN PROGRESS': 'In progress', 'IN REVIEW': 'In review', 'READY TO DEPLOY': 'Ready to deploy', 'BLOCKED': 'Blocked', 'DONE': 'Reported done', 'UNKNOWN': 'Unclassified' };
      var TC = { 'TODO': 't-mute', 'IN PROGRESS': 't-act', 'IN REVIEW': 't-dec', 'READY TO DEPLOY': 't-info', 'BLOCKED': 't-crit', 'DONE': 't-ok', 'UNKNOWN': 't-mute' };
      var rows = T.filter(function (t) { return t[3] !== 'RULE' && (st.o === 'All' || t[2] === st.o) && (st.c === 'All' || (st.c === 'Tasks' && t[4] === 'TASK') || (st.c === 'Findings' && t[4] === 'FINDING') || (st.c === 'Requirements' && t[4] === 'REQUIREMENT')); });
      var cnt = function (s) { return rows.filter(function (t) { return s === 'All' || t[3] === s; }).length; };
      var d = T.filter(function (t) { return t[0] === st.dlg; })[0];
      var mk = function (key, list) { return list.map(function (s) { var o = {}; o[key] = s; return { l: s, p: st[key] === s ? 'true' : 'false', pick: function () { put(o); } }; }); };
      return { owners: mk('o', ['All', 'Claude', 'Codex', 'User']), cats: mk('c', ['Tasks', 'Findings', 'Requirements', 'All']),
        stages: ['All'].concat(Object.keys(LAB)).map(function (s) { return { l: s === 'All' ? 'All stages' : LAB[s], c: String(cnt(s)), p: st.s === s ? 'true' : 'false', pick: function () { put({ s: s }); } }; }),
        tix: rows.filter(function (t) { return st.s === 'All' || t[3] === st.s; }).map(function (t) { return { id: t[0], t: t[1], o: t[2], lab: LAB[t[3]], tc: 'tag ' + TC[t[3]], open: function () { put({ dlg: t[0] }); } }; }),
        dlg: Boolean(d), closeDlg: function () { put({ dlg: '' }); },
        d: d ? { id: d[0], t: d[1], o: d[2], lab: LAB[d[3]], tc: 'tag ' + TC[d[3]], handoff: HO.replace('{id}', d[0]).replace('{t}', d[1]).replace('{o}', d[2]).replace('{sc}', 'as on the board').replace('{s}', LAB[d[3]]) } : { id: '', t: '', o: '', lab: '', tc: '', handoff: '' } };''',
    {'o': 'All', 'c': 'Tasks', 's': 'All', 'dlg': ''},
    [['Reported done', 't-ok', 'The board row says DONE. Only the user\'s acceptance on the live machine makes it DONE; agent review alone is IN REVIEW.', 'CLAUDE.md; R-086'],
     ['In review', 't-dec', 'Work is committed and waiting for review or for the user\'s acceptance.', 'docs/BOARD.md'],
     ['Ready to deploy', 't-info', 'Accepted work waiting for the release window ' + RELEASE[0] + '-' + RELEASE[1] + '.', 'docs/PROCESS.md'],
     ['Unclassified', 't-mute', 'A row whose stage word the page does not recognise; shown, never hidden.', 'DevelopmentBoard.jsx stageOf()']])

# 4 Audit (decision trail), newest first, CONFLICT column kept.
art('Audit', 'Audit', 'decision audit trail and release readiness (moved from the Orchestrator Operations tab)', LAN_RULE,
    '''<section class="card" style="margin-top:10px"><h3>Decision audit trail · today · newest first</h3><table class="tbl"><thead><tr><th>Time (IST)</th><th>Decision</th><th>Gate verdicts</th><th>Reasons</th><th>Conflict</th><th>code · config</th></tr></thead><tbody>
      <tr><td class="n">11:40:00</td><td>IDEA I-0436</td><td>checks PASS · backtest HOLD (shadow)</td><td>PDH breakout; spread 0.33%</td><td>none</td><td class="n">5b3d17e · c-41</td></tr><tr><td class="n">11:30:00</td><td>NO_TRADE</td><td>—</td><td>no setup</td><td>none</td><td class="n">5b3d17e · c-41</td></tr><tr><td class="n">11:26:00</td><td>IDEA I-0433</td><td>BLOCK premium_chase</td><td>ask +12.8% vs entry (limit 10%)</td><td>none</td><td class="n">5b3d17e · c-41</td></tr></tbody></table>
      <p class="note">Every decision is stamped with code_commit and config_id (T-365); past-dated rows in the live store are quarantined as REPLAYED_INTO_LIVE, never deleted.</p></section>
    <section class="card" style="margin-top:12px"><h3>Release readiness</h3><dl class="kv"><div><dt>Deployed</dt><dd>5b3d17e</dd></div><div><dt>Gate</dt><dd>PASS on 5b3d17e</dd></div><div><dt>Release window</dt><dd>''' + RELEASE[0] + '-' + RELEASE[1] + ''' (change freeze ''' + FREEZE[0] + '-' + FREEZE[1] + ''')</dd></div></dl></section>
    <p class="note">Name note: today /api/audit returns the news-feed source health. That moves to News feed states (T-402) and the old endpoint and its api-client caller are retired in T-403.4, so "Audit" means one thing only.</p>''',
    'return {};', None,
    [['code_commit', 't-info', 'The git commit of the code that made the decision.', 'T-365'],
     ['config_id', 't-info', 'The identifier of the configuration version used for the decision.', 'T-365'],
     ['REPLAYED_INTO_LIVE', 't-act', 'A row dated in the past that reached the live store (a replay leak). Quarantined and shown, never deleted.', 'T-365'],
     ['HOLD (shadow)', 't-dec', 'The backtest gate runs in shadow: it records HOLD but does not block the idea.', 'risk.yaml backtest_gate.mode']])

# 5 Ledger maintenance
art('Ledger', 'Ledger maintenance', 'Tracker data checks (today /ledger-maintenance redirects to Settings)', LAN_RULE,
    '''<section class="card" style="margin-top:10px"><h3>Personal ledger health</h3><table class="tbl"><thead><tr><th>Check</th><th>Result</th><th>Action</th></tr></thead><tbody>
      <tr><td>Fills vs Console tradebook (nightly reconcile)</td><td><span class="tag t-act">05 Oct: 1 unmatched</span></td><td>Open in Personal trades → Reconcile</td></tr><tr><td>Legs without a stop recorded</td><td><span class="tag t-act">4 this month</span></td><td>shown as "trade R unknown"; never imputed</td></tr><tr><td>Days without a capture run</td><td><span class="tag t-ok">none</span></td><td>—</td></tr><tr><td>Charges model version</td><td><span class="tag t-ok">costs.yaml 06 Oct 2026</span></td><td>re-check after a rate change</td></tr></tbody></table>
      <p class="note">No row is ever corrected automatically; differences are shown (T-376).</p></section>
    <section class="card" style="margin-top:12px"><h3>Repair record <span class="from">append-only · only if open question 2 is answered "repairs allowed"</span></h3><table class="tbl"><thead><tr><th>When (IST)</th><th>Who</th><th>What</th><th>Before</th><th>After</th><th>Reason</th></tr></thead><tbody><tr><td class="n">06 Oct 18:12</td><td>user (this PC)</td><td>leg L-2231 stop</td><td>none</td><td>76.60</td><td>stop written on the paper plan, missed at entry</td></tr></tbody></table>
      <p class="note">Repairs run only on this PC, outside the change freeze; the server refuses them from the LAN on HTTP and HTTPS. If the answer is "read-only", this section and every repair control are removed.</p></section>
    <p class="note">Name note: today /api/ledger-maintenance returns "weak" news stories with a BUY/SELL/HOLD signal per story. That endpoint is retired (T-403.5); the per-story signal is never shown again.</p>''',
    'return {};', None,
    [['trade R unknown', 't-act', 'A leg without a stop recorded at entry has no planned risk, so its R cannot be computed. It is never guessed.', 'M3; T-353'],
     ['reconcile', 't-info', 'Nightly comparison of your captured fills with the Console tradebook; a difference is listed, never fixed automatically.', 'T-376'],
     ['charges model', 't-info', 'The versioned cost table used for net P&L.', 'config/costs.yaml']])


# 6 UX designs: Approve needs a confirmation; status = glyph + word.
art('UxDesigns', 'UX designs', 'review and approve every design before it is built (T-390)', 'reviews on this PC only (LAN refused by the server)',
    '''<div class="grid2" style="margin-top:10px"><sc-for list="{{ds}}" as="d" hint-placeholder-count="4"><div class="card"><h3>{{d.k}}<span class="grow"></span><span class="{{d.tc}}"><span class="glyph" aria-hidden="true">{{d.gl}}</span>{{d.s}}</span></h3><b>{{d.t}}</b><div class="note">version {{d.v}} · last change {{d.when}}</div>
      <div class="chips" style="margin-top:8px"><a class="btn" href="#canvas">Open design canvas</a><button type="button" class="btn" onClick="{{d.approve}}">Approve…</button><button type="button" class="btn" onClick="{{d.change}}">Request changes…</button></div></div></sc-for></div>
    <p class="note">Status is a glyph and a word: ○ Draft · ◆ Waiting for your review · ✓ Approved · ▲ Changes requested · ● Being built · ■ Built. Comments are required for "Request changes" (4,000 characters). On a phone the cards are read-only.</p>
    <sc-if value="{{ask}}" hint-placeholder-val="{{false}}"><div class="dlg" role="dialog" aria-modal="true" aria-label="Confirm"><section><h3 style="margin:0">Approve this design?</h3><p style="margin:0">{{askName}} · version {{askV}}. Code is built only from an approved design; you can reopen it later.</p><div class="chips"><button type="button" class="btn btn-pri" onClick="{{confirm}}">Approve</button><button type="button" class="btn" onClick="{{cancel}}">Cancel</button></div></section></div></sc-if>''',
    '''var D = [['T-389', 'Orchestrator desk', '3'], ['T-391', 'Personal trades', '2'], ['T-392', 'Market insight', '2'], ['T-393', 'Design system', '1']];
      var G = { 'Waiting for your review': ['◆', 't-dec'], 'Approved': ['✓', 't-ok'], 'Changes requested': ['▲', 't-act'] };
      var set = function (k, v) { var o = {}; for (var x in st.s) o[x] = st.s[x]; o[k] = v; return o; };
      var a = D.filter(function (d) { return d[0] === st.ask; })[0];
      return { ds: D.map(function (d) { var s = st.s[d[0]] || 'Waiting for your review';
        return { k: d[0], t: d[1], v: d[2], s: s, gl: G[s][0], when: '08 Oct', tc: 'tag ' + G[s][1], approve: function () { put({ ask: d[0] }); }, change: function () { put({ s: set(d[0], 'Changes requested') }); } }; }),
        ask: Boolean(a), askName: a ? a[0] + ' ' + a[1] : '', askV: a ? a[2] : '', confirm: function () { put({ s: set(st.ask, 'Approved'), ask: '' }); }, cancel: function () { put({ ask: '' }); } };''',
    {'s': {}, 'ask': ''}, [])


def moved(name, title, route, to, why, extra=''):
    art(name, title, route + ' · this route moved', 'all devices',
        '''<section class="card" style="margin-top:40px;max-width:720px"><h3>This page moved</h3><p style="font-size:14px;margin:0 0 8px">''' + why + '''</p>''' + extra +
        '''<a class="btn btn-pri" href="#to">Go to ''' + to + '''</a><p class="note">The route redirects there automatically and keeps ?symbol= when present; the old name is removed from the page list (T-394.8).</p></section>''', 'return {};', None, [], 700)


moved('Fno', 'F&O (route)', '/fno', 'Market insight', 'F&amp;O analysis lives in Market insight (context first, then questions), and your F&amp;O trades on the desk and in Personal trades.',
      '<dl class="kv" style="margin-bottom:10px"><div><dt>Expiries and lot sizes</dt><dd>Market insight (Kite instrument list, T-392)</dd></div><div><dt>F&amp;O ban list</dt><dd>Session and checks (T-396)</dd></div></dl>')
moved('Signals', 'Signals (route)', '/signals', 'the desk (Watching → Observed)', 'Engine signals are in observe mode: recorded and shown on the desk, with no inbox item, and UNCALIBRATED (signal_engine.yaml). Signal performance and calibration, the old subject of this route, now live in Research lab → Gate evidence (T-399).')
moved('Analysis', 'Analysis (route)', '/analysis', 'Live chart', 'Technical analysis of one symbol is the Live chart page, with indicators and level groups. /analysis?symbol=X opens /chart?symbol=X.')
moved('Chat', 'Chat (route)', '/chat', 'AIAD Knowledge (this PC only)', 'Today /chat redirects to http://&lt;lan-host&gt;:3100, which is dead from a phone because AIAD binds to this PC only (aiad-web.service). On this PC the route opens AIAD Knowledge with ?symbol= kept; on a phone it shows this note instead of a dead link.')

# 11 Mapping: every item of today's pages with its new place or why it is retired (review must-fix 1 and 2).
MAP = [['System links', 'All ' + str(len(SYSTEM_LINKS)) + ' links of SYSTEM_LINKS (incl. AIAD Requests, Knowledge, History, AIAD API, the three API-docs links, Project Insight :4173)', 'System links cards, grouped MIA / MIA APIs / AIAD / Local AI'],
       ['System links', '"Check again"', 'kept'],
       ['Orchestrator Operations', 'Service health bar (Orchestrator, Athena, Insight, Tracker, Telegram :8003)', 'System links (Telegram card added) + shell strip'],
       ['Orchestrator Operations', 'Service performance + "Run performance batch" (POST) + request records', 'Batch jobs → "Service performance" entry (proposed); the POST runs on this PC only (refused from the LAN by the server)'],
       ['Orchestrator Operations', 'Audit trail (incl. CONFLICT column)', 'Audit page (CONFLICT kept)'],
       ['Orchestrator Operations', 'Release readiness', 'Audit page'],
       ['Development', 'Owner, Show (tasks / findings / requirements), search', 'Development toolbar'],
       ['Development', 'Stages To do, In progress, In review, Ready to deploy, Blocked, Reported done, Unclassified', 'Development stage chips with counts'],
       ['Development', 'Task dialog + "Copy agent handoff"', 'Development dialog; branch and freeze generated from CLAUDE.md / PROCESS.md'],
       ['Development', 'Standing rules (RULE, SUPERSEDED rows)', 'Development reference section'],
       ['Batch jobs', 'Incidents and warnings', 'Batch jobs banners (INCIDENT / WARNING)'],
       ['Batch jobs', 'Job tickets, detail, latest result, recorded runs', 'Batch jobs list + detail'],
       ['Batch jobs', 'Daily decision report job', 'Batch jobs list (Orchestrator)'],
       ['Batch jobs', 'Duration, "Open workspace", job error line', 'Batch jobs detail'],
       ['Batch jobs', 'Ban-list loader (POST)', 'Session and checks (T-396)'],
       ['/api/audit', 'News-feed source health', 'News feed states (T-402); endpoint + api-client.js caller retired (T-403.4)'],
       ['/api/ledger-maintenance', '"Weak" news stories with a BUY/SELL/HOLD signal per story', 'Retired (T-403.5). The per-story signal is never shown again'],
       ['/audit, /ledger-maintenance routes', 'Redirect to Settings', 'Audit page; Ledger maintenance page'],
       ['/fno, /signals, /analysis, /chat', 'Boundary files / redirects', 'Moved-route notes + redirects keeping ?symbol='],
       ['/ux-designs', 'Review flow incl. "Approve this design?" confirmation', 'UX designs (confirmation kept)'],
       ['/insight', 'Embedded original Insight', 'System links → "Insight original (compare)", this PC only']]
art('Mapping', 'Mapping: nothing dropped', 'every item of today\'s pages and where it goes', 'reference',
    '''<section class="card" style="margin-top:10px;padding:0"><table class="tbl"><thead><tr><th>Today (page or endpoint)</th><th>Item</th><th>New place, or why retired</th></tr></thead><tbody><sc-for list="{{m}}" as="r" hint-placeholder-count="20"><tr><td>{{r.a}}</td><td>{{r.b}}</td><td>{{r.c}}</td></tr></sc-for></tbody></table></section>''',
    'var M = ' + json.dumps(MAP, ensure_ascii=False) + '; return { m: M.map(function (r) { return { a: r[0], b: r[1], c: r[2] }; }) };', None, [])

# 12 Phone: the read-only claims drawn (review should-fix).
pbody = '''<div class="app"><header class="ptop"><b>System links</b><div class="chips" style="margin-top:6px"><span class="pill ro">read-only</span><span class="pill">checked 11:42:05</span><span class="pill demo">DEMO</span></div></header>
  <div class="plist"><sc-for list="{{rows}}" as="r" hint-placeholder-count="8"><div class="pcard"><div style="display:flex;justify-content:space-between;gap:8px"><b>{{r.n}}</b><span class="{{r.tc}}">{{r.s}}</span></div><div class="note">{{r.lan}}</div></div></sc-for>
  <div class="empty"><b>Batch jobs, Audit, Ledger, UX designs on the phone</b>Read-only: no write control is rendered, and the server refuses LAN writes on HTTP and HTTPS. Development is not served to the LAN.</div></div>
  <div class="pfoot">DEMO DATA · no 127.0.0.1 link is ever shown here</div></div>'''
pscript = '''class Component extends DCLogic { renderVals() { var S = ''' + json.dumps([[s[1], s[2], s[7]] for s in SL[:8]], ensure_ascii=False) + ''';
  return { rows: S.map(function (s) { return { n: s[0], s: s[1], tc: 'tag ' + (s[1] === 'UP' ? 't-ok' : s[1] === 'DEGRADED' ? 't-act' : 't-crit'), lan: s[2] === 'this PC only' ? 'this PC only (no link)' : 'opens through the gateway' }; }) }; } }'''
write(F, 'Phone.dc.html', page('Secondary pages phone', pbody, pscript, 390, 844, CSS))
