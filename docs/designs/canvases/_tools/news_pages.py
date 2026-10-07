import json
from ds_build import page, write, canvas, STD_BOARDS
import gen_teaching
import gen_states

F = 'news'
canvas(F, 'News Redesign', STD_BOARDS(1000))
N = [['11:31', 'Reuters', 'Global', 'Brent rises 1.2% as supply concerns return', ['Oil', 'ONGC', 'RELIANCE'], True, 'Oil prices rose after ...', 'Higher crude can raise input costs for refiners and weigh on the rupee.'],
     ['11:05', 'Moneycontrol', 'India', 'Reliance announces date for Q2 results: Fri 16 Oct', ['RELIANCE'], True, 'The company will report ...', 'A results date inside an open idea\'s horizon is an event flag on the card.'],
     ['10:40', 'Economic Times', 'India', 'Bank credit growth slows to 11.2% in September', ['Banks', 'HDFCBANK', 'BANKNIFTY'], True, 'RBI data showed ...', 'Bank stocks are about a third of NIFTY by weight.'],
     ['09:58', 'Bloomberg', 'Global', 'US 10-year yield steady ahead of Fed minutes', ['Rates'], False, 'Treasury yields ...', 'Global rates move foreign flows into Indian equities.'],
     ['08:30', 'Business Standard', 'India', 'IT services firms see muted deal wins, says report', ['IT', 'TCS', 'INFY'], False, 'A brokerage report ...', 'IT is the second-largest NIFTY sector.'],
     ['Yesterday 21:10', 'Reuters', 'Global', 'Asian markets set for mixed open', ['Markets'], False, 'Futures pointed ...', 'Older context, not a live update.']]
body = '''<div class="page">
  <header class="strip"><div class="seg" role="group" aria-label="Window"><sc-for list="{{wins}}" as="w" hint-placeholder-count="3"><button type="button" aria-pressed="{{w.p}}" onClick="{{w.pick}}">{{w.l}}</button></sc-for></div>
    <div class="chips"><sc-for list="{{filters}}" as="f" hint-placeholder-count="4"><button type="button" class="chip" aria-pressed="{{f.p}}" onClick="{{f.pick}}">{{f.l}}</button></sc-for></div>
    <span class="pill">Feed updated 11:40 · 9 sources responded</span><div class="spacer"></div><button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <div class="split" style="margin-top:10px;grid-template-columns:minmax(0,7fr) minmax(0,5fr)">
    <section class="card" style="padding:0" aria-label="Stories"><div class="lanehead"><span>{{countText}}</span><span>newest first · publication time</span></div>
      <sc-for list="{{rows}}" as="r" hint-placeholder-count="6"><button type="button" class="{{r.cls}}" onClick="{{r.open}}" aria-current="{{r.cur}}" style="grid-template-columns:110px minmax(0,1fr) auto"><span class="num c-dim" style="font-size:12px">{{r.t}}</span><span class="r-main"><span class="r-name" style="white-space:normal">{{r.h}}</span><span class="r-sub">{{r.src}} · {{r.reg}} · {{r.tags}}</span></span><span class="r-side"><sc-if value="{{r.mine}}" hint-placeholder-val="{{false}}"><span class="tag t-dec">YOUR SYMBOLS</span></sc-if></span></button></sc-for></section>
    <section class="card" aria-label="Story"><h3>{{d.src}} · {{d.t}} (publication time)</h3><h2 style="margin:0 0 8px;font-size:16px">{{d.h}}</h2>
      <p style="margin:0;font-size:13.5px">{{d.sum}}</p>
      <div class="card inset" style="margin-top:10px"><h3>India context (editorial, not a trade call)</h3><p style="margin:0;font-size:13px">{{d.ctx}}</p></div>
      <dl class="kv" style="margin-top:10px"><div><dt>Touches</dt><dd>{{d.tags}}</dd></div><div><dt>On the desk</dt><dd>{{d.desk}}</dd></div></dl>
      <a class="btn" style="margin-top:10px" href="#source">Read the original source</a></section>
  </div>
  <div class="foot"><span>DEMO DATA · prototype of T-402</span><span>Headlines are context, never a signal.</span></div>
</div>'''
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { win: '3d', f: 'all', sel: 1, learn: false }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); }, N = __N__;
    var list = N.map(function (n, i) { return { n: n, i: i }; }).filter(function (x) { return st.f === 'all' || (st.f === 'mine' && x.n[5]) || (st.f === 'india' && x.n[2] === 'India') || (st.f === 'global' && x.n[2] === 'Global'); });
    var d = N[st.sel];
    return {
      wins: [['1d', 'Recent'], ['3d', '3 days'], ['7d', '7 days']].map(function (w) { return { l: w[1], p: st.win === w[0] ? 'true' : 'false', pick: function () { put({ win: w[0] }); } }; }),
      filters: [['all', 'All'], ['mine', 'Your trades and ideas'], ['india', 'India'], ['global', 'Global']].map(function (f) { return { l: f[1], p: st.f === f[0] ? 'true' : 'false', pick: function () { put({ f: f[0] }); } }; }),
      learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      countText: list.length + ' matching stories',
      rows: list.map(function (x) { return { t: x.n[0], h: x.n[3], src: x.n[1], reg: x.n[2], tags: x.n[4].join(' · '), mine: x.n[5], cls: 'row' + (st.sel === x.i ? ' is-sel' : ''), cur: st.sel === x.i ? 'true' : 'false', open: function () { put({ sel: x.i }); } }; }),
      d: { src: d[1], t: d[0], h: d[3], sum: d[6], ctx: d[7], tags: d[4].join(' · '), desk: d[5] ? 'symbol in your open trades or ideas (RELIANCE idea I-0436; BANKNIFTY trade)' : 'no open trade or idea on these symbols' }
    };
  }
}'''.replace('__N__', json.dumps(N, ensure_ascii=False))
write(F, 'Main.dc.html', page('News', body, script, 1440, 1000))
pbody = '''<div class="app"><header class="ptop"><b>News</b><div class="chips" style="margin-top:6px"><span class="pill">updated 11:40</span><span class="pill demo">DEMO</span></div></header><div class="plist"><sc-for list="{{rows}}" as="r" hint-placeholder-count="6"><div class="pcard"><div class="note" style="margin:0">{{r.t}} · {{r.s}}</div><b>{{r.h}}</b></div></sc-for></div><div class="pfoot">DEMO DATA</div></div>'''
pscript = '''class Component extends DCLogic { renderVals() { var N = __N__; return { rows: N.map(function (n) { return { t: n[0], s: n[1], h: n[3] }; }) }; } }'''.replace('__N__', json.dumps(N, ensure_ascii=False))
write(F, 'Phone.dc.html', page('News phone', pbody, pscript, 390, 844))
gen_states.write(F, {'title': 'News states', 'h1': 'News: feed states', 'intro': 'Publication time, not fetch time, orders the list. Older context is labelled as such.', 'lanes_title': 'Feed',
    'lanes': [['Feed', 'GET /api/news', True, [['CHECKING', 'sources being refreshed', 'dec'], ['UPDATED', 'time and sources responded', 'ok'], ['PARTIAL', 'N source errors listed', 'act'], ['EMPTY', 'reason shown', 'end']]]],
    'tiles_title': 'States', 'tiles': [['No source responded', 'UNAVAILABLE', 't-crit', '0 sources responded', 'red', 'Check the AI service logs, then refresh.', ''], ['Older context', 'OLDER', 't-mute', 'Yesterday 21:10', 'grey', 'Not a live update; labelled.', ''], ['No match', 'EMPTY', 't-info', 'No stories match these filters', 'grey', 'Widen the window.', ''], ['Phone', 'READ-ONLY', 't-info', 'read-only', 'blue', 'Headline list.', '']]})
t = dict(gen_teaching.PAGES['mi-design'])
t.update({'title': 'News teaching', 'h1': 'News: teaching the user', 'intro': 'News teaches reading time and source first and treating India context as editorial background, not a call.',
          'why': {'chip': 'YOUR SYMBOLS', 'chipCls': 'chip t-dec', 'text': 'This story names RELIANCE, which has an open idea on the desk (I-0436). A results date inside the horizon of an idea is an event flag on the card.'},
          'tour': [['Window and filters', 'Recent, 3 or 7 days; your trades and ideas first if you want.'], ['List', 'Publication time, source, region and the symbols it touches.'], ['Story', 'Summary, India context (editorial), link to the original.']]})
gen_teaching.write(F, t)
