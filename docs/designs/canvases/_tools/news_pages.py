"""T-402 News canvas (Main, Phone, States, Teaching). Revised 8 Oct 2026 for docs/reviews/2026-10/ux-T-402-review.md.
Run from this folder: python news_pages.py. Writes ../news/project/*. All stories are DEMO data.
The India context lines are the real output of core/athena/app/ai/src/services/news_context.py on the demo text
(imported below), never typed in."""
import importlib.util
import json
import os

import ds_build
import gen_teaching
import gen_states
from ds_build import page, write, canvas, STD_BOARDS

_TOOLS = os.path.dirname(os.path.abspath(__file__))
_CANVASES = os.path.dirname(_TOOLS)
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(_CANVASES)))
ds_build.ROOT = gen_teaching.ROOT = gen_states.ROOT = _CANVASES   # write into canvases/<folder>/project

_spec = importlib.util.spec_from_file_location('news_context', os.path.join(_REPO, 'core', 'athena', 'app', 'ai', 'src', 'services', 'news_context.py'))
news_context = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(news_context)

F = 'news'
canvas(F, 'News Redesign', STD_BOARDS(1050))

# DEMO stories: [published (IST) or None, sort key, publisher, via, region, headline, name-matched symbols,
#                on your desk, RSS summary, outlets in the cluster]
RAW = [['08 Oct 10:40', 20261008104000, 'Economic Times', '', 'India', 'Bank credit growth slows to 11.2% in September', ['HDFCBANK', 'BANKNIFTY'], True, 'RBI data showed bank credit growth slowed in the fortnight to late September ...', 1],
       ['08 Oct 11:31', 20261008113100, 'Reuters', 'Google News', 'Global', 'Brent rises 1.2% as supply concerns return', ['ONGC', 'RELIANCE'], True, 'Oil prices rose on Wednesday after ...', 4],
       ['08 Oct 11:05', 20261008110500, 'Moneycontrol', '', 'India', 'Reliance announces date for Q2 results: Fri 16 Oct', ['RELIANCE'], True, 'The company will report its results for the quarter ended September ...', 2],
       ['08 Oct 09:58', 20261008095800, 'Bloomberg', 'Google News', 'US', 'US 10-year Treasury yield steady ahead of Fed minutes', [], False, 'Treasury yields held near ...', 3],
       ['08 Oct 08:30', 20261008083000, 'Business Standard', '', 'India', 'IT services firms see muted deal wins, says report', ['TCS', 'INFY'], False, 'A brokerage report said large deal wins ...', 1],
       ['07 Oct 21:10', 20261007211000, 'Reuters', 'Google News', 'Global', 'Asian markets set for mixed open', [], False, 'Futures pointed to a mixed start ...', 2],
       [None, 0, 'Livemint', '', 'India', 'Monsoon withdrawal begins from north-west India', [], False, 'The weather office said ...', 1]]
N = []
for r in RAW:
    ch = news_context.india_channels(r[5], r[8])
    N.append({'t': r[0] or 'Publication time unknown', 'k': r[1], 'pub': r[2], 'via': r[3], 'reg': r[4], 'h': r[5], 'sym': r[6], 'mine': r[7],
              'sum': r[8], 'n': r[9], 'ctx': [[c['channel'], c['interpretation']] for c in ch]})
# Publication time, newest first; undated last (review must-fix 1).
N.sort(key=lambda x: (x['k'] == 0, -x['k']))

CSS = '''
.row.is-sel{box-shadow:inset 3px 0 0 var(--dec);background:var(--s3)}
.grp{padding:6px 12px;font-size:11.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim);border-top:1px solid var(--line);background:var(--s2)}
.search{background:var(--s2);border-radius:6px;padding:5px 9px;min-height:32px;width:190px}
.nm{font-size:10.5px;font-weight:600;color:var(--dec);border:1px solid var(--decL);border-radius:4px;padding:0 5px}
'''

body = '''<div class="page">
  <header class="strip"><div class="seg" role="group" aria-label="Publication window"><sc-for list="{{wins}}" as="w" hint-placeholder-count="3"><button type="button" aria-pressed="{{w.p}}" onClick="{{w.pick}}">{{w.l}}</button></sc-for></div>
    <div class="chips" role="group" aria-label="Filter"><sc-for list="{{filters}}" as="f" hint-placeholder-count="5"><button type="button" class="chip" aria-pressed="{{f.p}}" onClick="{{f.pick}}">{{f.l}}</button></sc-for></div>
    <input type="search" class="search" placeholder="Search headlines" aria-label="Search headlines"></input>
    <span class="pill"><span class="dot"></span>9 of 24 feeds responded · updated 11:40 IST 8 Oct</span><div class="spacer"></div>
    <button type="button" class="btn">Refresh</button><button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <div class="chips" style="margin-top:6px"><span class="note" style="margin:0">Prototype only:</span><button type="button" class="chip" aria-pressed="{{deskFail}}" onClick="{{toggleDesk}}">Simulate: desk symbol list failed</button></div>
  <div class="split" style="margin-top:8px;grid-template-columns:minmax(0,7fr) minmax(0,5fr)">
    <section class="card" style="padding:0" aria-label="Stories"><div class="lanehead"><span>{{countText}}</span><span>newest first · by publication time</span></div>
      <sc-if value="{{mineUnavailable}}" hint-placeholder-val="{{false}}"><div class="empty" style="margin:8px 12px"><b>Your symbols: UNAVAILABLE</b>The desk symbol list did not load, so no story can be matched to your trades and ideas. This does not mean none of them is affected.</div></sc-if>
      <sc-for list="{{rows}}" as="r" hint-placeholder-count="7"><sc-if value="{{r.grp}}" hint-placeholder-val="{{false}}"><div class="grp">Publication time unknown</div></sc-if><button type="button" class="{{r.cls}}" onClick="{{r.open}}" aria-current="{{r.cur}}" style="grid-template-columns:120px minmax(0,1fr) auto"><span class="num c-dim" style="font-size:12px">{{r.t}}</span><span class="r-main"><span class="r-name" style="white-space:normal">{{r.h}}</span><span class="r-sub">{{r.src}} · {{r.reg}} · {{r.tags}}</span></span><span class="r-side"><sc-if value="{{r.mine}}" hint-placeholder-val="{{false}}"><span class="nm">YOUR SYMBOLS · name match</span></sc-if></span></button></sc-for></section>
    <section class="card" aria-label="Story"><h3>{{d.src}} · {{d.t}} <span class="from">publication time</span></h3><h2 style="margin:0 0 8px;font-size:16px"><a href="#publisher" target="_blank" rel="noopener noreferrer" style="color:inherit">{{d.h}}</a></h2>
      <p class="note" style="margin:0 0 2px">Summary from {{d.pub}} (feed snippet, at most 500 characters; the article itself is not fetched)</p>
      <p style="margin:0;font-size:13.5px">{{d.sum}}</p>
      <dl class="kv" style="margin-top:10px"><div><dt>Reported by</dt><dd>{{d.outlets}}</dd></div><div><dt>Names matched</dt><dd>{{d.tags}}</dd></div><div><dt>On the desk</dt><dd>{{d.desk}}</dd></div><div><dt>Event calendar</dt><dd>{{d.ev}}</dd></div></dl>
      <div class="card inset" style="margin-top:10px"><h3>India context <span class="from">MarketMind keyword rule · possible channel, not proven cause · not from the publisher</span></h3>
        <sc-for list="{{d.ctx}}" as="c" hint-placeholder-count="1"><p style="margin:0 0 4px;font-size:13px"><b>{{c.ch}}:</b> {{c.tx}}</p></sc-for>
        <sc-if value="{{d.noCtx}}" hint-placeholder-val="{{false}}"><p class="note" style="margin:0">No keyword rule matched this story. Nothing is added.</p></sc-if></div>
      <a class="btn" style="margin-top:10px" href="#publisher" target="_blank" rel="noopener noreferrer">Read at {{d.pub}} ↗</a></section>
  </div>
  <div class="foot"><span>DEMO DATA · prototype of T-402 (revised after the 8 Oct review)</span><span>Headlines are context, never a signal. No AI summary, no sentiment score.</span></div>
</div>'''

script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { win: '3d', f: 'all', sel: 0, learn: false, deskFail: false }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); }, N = __N__;
    var list = N.map(function (n, i) { return { n: n, i: i }; }).filter(function (x) { return st.f === 'all' || (st.f === 'mine' && !st.deskFail && x.n.mine) || x.n.reg === st.f; });
    var d = N[st.sel], seenUndated = false;
    var src = function (n) { return n.pub + (n.via ? ' (via ' + n.via + ')' : ''); };
    return {
      wins: [['3d', 'Recent · 3 days'], ['7d', '7 days'], ['30d', '30 days']].map(function (w) { return { l: w[1], p: st.win === w[0] ? 'true' : 'false', pick: function () { put({ win: w[0] }); } }; }),
      filters: [['all', 'All'], ['mine', st.deskFail ? 'Your symbols: UNAVAILABLE' : 'Your symbols (name match)'], ['India', 'India'], ['Global', 'Global'], ['US', 'US']].map(function (f) { return { l: f[1], p: st.f === f[0] ? 'true' : 'false', pick: function () { put({ f: f[0] }); } }; }),
      learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      deskFail: st.deskFail ? 'true' : 'false', toggleDesk: function () { put({ deskFail: !st.deskFail }); },
      mineUnavailable: st.deskFail && st.f === 'mine',
      countText: list.length + ' stories · ' + N.reduce(function (a, n) { return a + n.n; }, 0) + ' outlet reports grouped',
      rows: list.map(function (x) { var g = !x.n.k && !seenUndated; if (!x.n.k) seenUndated = true; return { grp: g, t: x.n.k ? x.n.t : '—', h: x.n.h, src: src(x.n), reg: x.n.reg, tags: x.n.sym.length ? x.n.sym.join(' · ') : 'no symbol named', mine: x.n.mine && !st.deskFail, cls: 'row' + (st.sel === x.i ? ' is-sel' : ''), cur: st.sel === x.i ? 'true' : 'false', open: function () { put({ sel: x.i }); } }; }),
      d: { src: src(d), pub: d.pub, t: d.t, h: d.h, sum: d.sum, ctx: d.ctx.map(function (c) { return { ch: c[0], tx: c[1] }; }), noCtx: d.ctx.length === 0,
        outlets: d.n + (d.n === 1 ? ' outlet' : ' outlets') + ' (duplicates grouped; not fact verification)', tags: d.sym.length ? d.sym.join(' · ') + ' (name match, can be wrong)' : 'none',
        desk: st.deskFail ? 'UNAVAILABLE (desk symbol list not loaded)' : d.mine ? 'name matches a symbol in your open trades or ideas (RELIANCE idea I-0436; BANKNIFTY trade)' : 'no open trade or idea on these names',
        ev: d.sym.indexOf('RELIANCE') >= 0 ? 'Not in the event calendar (event_calendar.yaml has no RELIANCE entry). A date in a headline does not create one.' : 'Not in the event calendar' }
    };
  }
}'''.replace('__N__', json.dumps(N, ensure_ascii=False))
write(F, 'Main.dc.html', page('News', body, script, 1440, 1050, CSS))

# ---- Phone: rows are 44 px buttons that open the reader (review must-fix 7). Read-only; no Refresh on the LAN.
PCSS = CSS + '''
.pchips{display:flex;gap:6px;overflow-x:auto;padding:8px 16px 0}
.pchips .chip{min-height:44px;flex:none}
.prow{display:block;width:100%;text-align:left;background:var(--s1);border:1px solid var(--line);border-radius:10px;padding:10px 12px;min-height:44px;cursor:pointer;color:var(--tx)}
'''
pbody = '''<div class="app"><header class="ptop"><b>News</b><div class="chips" style="margin-top:6px"><span class="pill ro">read-only</span><span class="pill">9 of 24 feeds · 11:40 IST 8 Oct</span><span class="pill demo">DEMO</span></div></header>
  <sc-if value="{{isList}}" hint-placeholder-val="{{true}}"><div class="pchips" role="group" aria-label="Filter"><sc-for list="{{filters}}" as="f" hint-placeholder-count="4"><button type="button" class="chip" aria-pressed="{{f.p}}" onClick="{{f.pick}}">{{f.l}}</button></sc-for></div>
    <div class="plist"><sc-for list="{{rows}}" as="r" hint-placeholder-count="7"><button type="button" class="prow" onClick="{{r.open}}"><div class="note" style="margin:0">{{r.t}} · {{r.s}}</div><b>{{r.h}}</b><sc-if value="{{r.mine}}" hint-placeholder-val="{{false}}"><div style="margin-top:4px"><span class="nm">YOUR SYMBOLS · name match</span></div></sc-if></button></sc-for></div></sc-if>
  <sc-if value="{{isReader}}" hint-placeholder-val="{{false}}"><div style="padding:12px 16px;display:flex;flex-direction:column;gap:8px"><button type="button" class="btn" onClick="{{back}}">← All stories</button>
    <div class="note" style="margin:0">{{d.src}} · {{d.t}} (publication time)</div><b style="font-size:16px">{{d.h}}</b><p class="note" style="margin:0">Summary from {{d.pub}}</p><p style="margin:0">{{d.sum}}</p>
    <p class="note" style="margin:0">Reported by {{d.n}} · India context: {{d.ctx}}</p>
    <a class="btn btn-pri" style="min-height:44px" href="#publisher" target="_blank" rel="noopener noreferrer">Read at {{d.pub}} ↗</a></div></sc-if>
  <div class="pfoot">DEMO DATA · Refresh is on the PC only (it starts outbound fetches).</div></div>'''
pscript = '''class Component extends DCLogic { constructor(p) { super(p); this.state = { f: 'all', sel: -1 }; } renderVals() { var self = this, st = this.state, N = __N__;
  var src = function (n) { return n.pub + (n.via ? ' (via ' + n.via + ')' : ''); }, d = N[st.sel] || N[0];
  return { isList: st.sel < 0, isReader: st.sel >= 0, back: function () { self.setState({ sel: -1 }); },
    filters: [['all', 'All'], ['mine', 'Your symbols'], ['India', 'India'], ['Global', 'Global']].map(function (f) { return { l: f[1], p: st.f === f[0] ? 'true' : 'false', pick: function () { self.setState({ f: f[0] }); } }; }),
    rows: N.map(function (n, i) { return { n: n, i: i }; }).filter(function (x) { return st.f === 'all' || (st.f === 'mine' && x.n.mine) || x.n.reg === st.f; }).map(function (x) { return { t: x.n.k ? x.n.t : 'time unknown', s: src(x.n), h: x.n.h, mine: x.n.mine, open: function () { self.setState({ sel: x.i }); } }; }),
    d: { src: src(d), pub: d.pub, t: d.t, h: d.h, sum: d.sum, n: d.n + (d.n === 1 ? ' outlet' : ' outlets'), ctx: d.ctx.length ? d.ctx[0][0] + ' (keyword rule, not proven cause)' : 'no rule matched' } }; } }'''.replace('__N__', json.dumps(N, ensure_ascii=False))
write(F, 'Phone.dc.html', page('News phone', pbody, pscript, 390, 844, PCSS))

gen_states.write(F, {'title': 'News states', 'h1': 'News: feed states', 'intro': 'Publication time, not fetch time, orders the list; undated stories sit last. Counts name what they count: feeds that responded, outlets that reported a story. Events come only from the event calendar.', 'lanes_title': 'Feed',
    'lanes': [['Feed', 'GET /api/news · polled every 90 s (15 s while refreshing), skipped while the tab is hidden', True, [['CHECKING', 'feeds being refreshed', 'dec'], ['UPDATED', 'time and "n of 24 feeds responded"', 'ok'], ['PARTIAL', 'feed errors listed', 'act'], ['STALE', 'older than 2x the ingest interval (30 min)', 'act'], ['EMPTY', 'reason shown', 'end']]]],
    'tiles_title': 'States', 'tiles': [
        ['Checking feeds', 'CHECKING', 't-dec', 'checking feeds · last update 11:40 IST 8 Oct', 'blue', 'The list stays; nothing is cleared while feeds refresh.', ''],
        ['Some feeds failed', 'PARTIAL', 't-act', '9 of 24 feeds responded · 15 errors', 'amber', 'Each failed feed listed with its error.', 'market_feed.py rotating batch of up to 24.'],
        ['Feed old', 'STALE', 't-act', 'updated 10:52 IST 8 Oct · 48 min ago', 'amber', 'Shown when the last update is older than 2x the ingest interval (15 min default).', 'market_feed.py ingest interval.'],
        ['No feed responded', 'UNAVAILABLE', 't-crit', '0 of 24 feeds responded', 'red', 'Check the AI service logs, then refresh.', ''],
        ['Desk list missing', 'UNAVAILABLE', 't-crit', 'Your symbols: UNAVAILABLE', 'red', 'The name match cannot run; this is not "nothing of yours".', ''],
        ['In the event calendar', 'EVENT', 't-dec', 'In the event calendar: <symbol> <kind> <date> (source, updated)', 'blue', 'Shown only when event_calendar.yaml has a primary-sourced entry; otherwise "Not in the event calendar".', 'event_calendar.yaml; T-316.'],
        ['Undated story', 'TIME UNKNOWN', 't-mute', 'Publication time unknown', 'grey', 'Listed last, under its own heading, never mixed into the time order.', ''],
        ['Older context', 'OLDER', 't-mute', '07 Oct 21:10 IST', 'grey', 'Not a live update; labelled with its date.', ''],
        ['No match', 'EMPTY', 't-info', 'No stories match these filters', 'grey', 'Widen the window or clear the search.', ''],
        ['Phone', 'READ-ONLY', 't-info', 'read-only · no Refresh', 'blue', 'Tap a headline to read it; "Read at <publisher>" opens the source.', 'web-access.mjs.']]})

gen_teaching.write(F, {
    'title': 'News teaching', 'h1': 'News: teaching the user',
    'intro': 'News teaches reading time and source first: publication time vs fetch time, feed vs publisher, how duplicates are grouped, what the India context rule is (a keyword match, not a cause), and why "your symbols" is a name match.',
    'why': {'chip': 'YOUR SYMBOLS · name match', 'chipCls': 'chip t-dec', 'text': 'The headline contains "Reliance", and RELIANCE is in your open ideas (I-0436). Names are matched by keywords, so a match can be wrong. The results date in the headline is not an event flag: only the event calendar creates those.'},
    'gl0': {'pre': '08 Oct 11:31 IST', 'term': 'publication time', 'post': '· Reuters', 'plain': 'When the publisher released the story. The list is ordered by it, newest first; stories without one are listed last.', 'source': 'market_feed.py publishedAt'},
    'review': [['Stories today', '6 dated · 1 undated'], ['Feeds that responded', '9 of 24'], ['Your symbols matched', '3 stories (name match)'], ['Events added from news', 'none (only the event calendar adds events)', 'ok'], ['To learn', 'Nothing is graded here: news is context, never a signal.']],
    'cmp': {'title': 'Story reader', 'rows': [['Reported by', '4 outlets'], ['India context', 'Energy / transport (keyword rule)'], ['Event calendar', 'not in the calendar']],
            'learn': '"Reported by 4 outlets" means four publishers ran the same story and MarketMind grouped them. It is not a check that the story is true.',
            'look': 'the publication time and the publisher first, then whether the story is already in the event calendar.'},
    'glossary': [
        ['Publication time vs fetch time', 'Publication time is when the publisher released the story; fetch time is when MarketMind read the feed.', 'The list uses publication time; the strip shows the fetch time ("updated 11:40 IST").', 'market_feed.py publishedAt'],
        ['Feed vs publisher', 'A feed is a channel MarketMind reads (for example Google News India); the publisher is the outlet that wrote the story.', 'Rows show the publisher, with "via Google News" when it came through that feed.', 'market_feed.py source field'],
        ['Feeds responded', 'How many feeds of the current batch answered.', 'Counts feeds, not outlets: "9 of 24 feeds responded".', 'market_feed.py feed batch'],
        ['Deduplication (outlets)', 'The same story from several outlets is grouped into one row.', '"Reported by N outlets" is that count; it is not fact verification.', 'market_feed.py clustering'],
        ['India context (keyword rule)', 'A fixed keyword list maps a story to a possible channel into Indian markets.', 'Labelled "possible channel, not proven cause, not from the publisher"; nothing is shown when no rule matches.', 'news_context.py'],
        ['Name match', 'A symbol tagged because its name appears in the text.', 'Can be wrong (a name used in another sense). If the desk list is missing the filter says UNAVAILABLE.', 'market_feed.py ticker matching'],
        ['Event calendar', 'Dated events (results, RBI policy, budget) entered from a primary source.', 'News never creates an event; the reader only says whether the calendar has one.', 'event_calendar.yaml; T-316'],
        ['Feed snippet', 'The short summary the publisher puts in its feed.', 'Shown as "Summary from <publisher>", at most 500 characters; the article body is never fetched.', 'market_feed.py summary limit'],
    ],
    'tour': [['Window and filters', 'Recent (3 days), 7 or 30 days; region; your symbols (name match); search.'], ['List', 'Publication time, publisher (via feed), region and the names it matched.'],
             ['Story', 'Summary from the publisher, outlets that reported it, event calendar check.'], ['India context', 'A keyword rule names a possible channel; it is not a cause and not a call.'], ['Source', '"Read at <publisher>" opens the original in a new tab.']]})
