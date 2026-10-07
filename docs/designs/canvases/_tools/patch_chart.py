import os, re
R = os.path.dirname(__file__)

# ---- desk Main: docked chart -> on-demand drawer
p = os.path.join(R, 'desk-design', 'project', 'Main.dc.html')
s = open(p, encoding='utf-8').read()
start = s.index('          <div class="card chart">')
end = s.index('<div class="card">', start)
chart_block = s[start:end]
s = s[:start] + s[end:]
drawer = '''
  <sc-if value="{{chartOpen}}" hint-placeholder-val="{{false}}">
    <div class="drawer" role="dialog" aria-modal="false" aria-label="Chart of the selected row">
''' + chart_block.replace('<div class="card chart">', '<div class="card chart">').replace('<h3>Chart · {{sel.chartWhat}}', '<h3>Chart · {{sel.name}} · {{sel.chartWhat}}') + '''      <div class="drawer-foot"><span>Reference only. Opened by you; nothing loads until you open it. Esc closes.</span><button type="button" class="btn" onClick="{{closeChart}}">Close chart</button></div>
    </div>
  </sc-if>
'''
s = s.replace('  <div class="foot"><span>DEMO DATA · illustrative prices and lot sizes · prototype of T-389</span>', drawer + '  <div class="foot"><span>DEMO DATA · illustrative prices and lot sizes · prototype of T-389</span>', 1)
s = s.replace('.casebody{display:grid;grid-template-columns:minmax(0,1fr) minmax(300px,43%);',
              '.casebody{display:grid;grid-template-columns:minmax(0,1fr) minmax(260px,32%);')
s = s.replace('.foot{margin-top:12px;', '''.drawer{position:fixed;top:0;right:0;bottom:0;width:min(760px,100%);background:#11161d;border-left:1px solid #3a4352;padding:14px;overflow:auto;z-index:20;display:flex;flex-direction:column;gap:10px}
.drawer .card{flex:1 1 auto}
.drawer-foot{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;font-size:12px;color:var(--dim)}
.foot{margin-top:12px;''', 1)
# Open chart control in case header actions (for every row, not only tradable)
s = s.replace('''        <div class="acts">
          <sc-if value="{{sel.tradable}}" hint-placeholder-val="{{true}}">''', '''        <div class="acts">
          <button type="button" class="btn" onClick="{{openChart}}" aria-keyshortcuts="F"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 19V5"></path><path d="M4 19h16"></path><path d="M7 15l4-5 3 3 5-6"></path></svg>Open chart (F)</button>
          <sc-if value="{{sel.tradable}}" hint-placeholder-val="{{true}}">''', 1)
s = s.replace("tf: '5m', learn: true,", "tf: '5m', chartOpen: false, learn: true,")
s = s.replace("      else if (k === 'Escape') self.put({ tier: 'all' });",
              "      else if (k === 'f' || k === 'F') self.put({ chartOpen: true });\n      else if (k === 'Escape') { if (st.chartOpen) self.put({ chartOpen: false }); else self.put({ tier: 'all' }); }")
s = s.replace("      lanes: lanes, filters: filters, onKey: keys,",
              "      chartOpen: st.chartOpen, openChart: function () { self.put({ chartOpen: true }); }, closeChart: function () { self.put({ chartOpen: false }); },\n      lanes: lanes, filters: filters, onKey: keys,", 1)
s = s.replace('<span><kbd>c</kbd> copy symbol</span>', '<span><kbd>c</kbd> copy symbol</span><span><kbd>F</kbd> open chart</span>')
s = s.replace("'Press \"why?\" on any step or chip for the rule behind it. Learn mode adds explanation lines; switch it off for a compact desk.'",
              "'Press \"why?\" on any step for the rule behind it. Charts are reference only: press F or \"Open chart\" when you want one.'")
open(p, 'w', encoding='utf-8').write(s)
print('desk main', 'drawer' in s, s.count('class="card chart"'))

# ---- desk Phone: add Open chart sheet
p = os.path.join(R, 'desk-design', 'project', 'Phone.dc.html')
s = open(p, encoding='utf-8').read()
s = s.replace('''      <h2>{{d.name}}</h2>
      <div class="kind">{{d.kind}}</div>''', '''      <h2>{{d.name}}</h2>
      <div class="kind">{{d.kind}}</div>
      <button type="button" class="back" style="margin-top:8px" onClick="{{openChart}}">Open chart</button>
      <sc-if value="{{chartOpen}}" hint-placeholder-val="{{false}}">
        <div class="sheet" role="dialog" aria-modal="false" aria-label="Chart">
          <div class="sh"><h3>Chart · reference only</h3><button type="button" class="back" style="margin-left:auto" onClick="{{closeChart}}">Close</button></div>
          <svg viewBox="0 0 358 200" role="img" aria-label="Premium chart with entry, stop and target lines (DEMO)"><rect x="0" y="0" width="358" height="200" rx="6" fill="#12161c"></rect><line x1="6" x2="352" y1="40" y2="40" stroke="#79b8ff" stroke-dasharray="2 3"></line><line x1="6" x2="352" y1="92" y2="92" stroke="#8fa3bf" stroke-dasharray="5 3"></line><line x1="6" x2="352" y1="150" y2="150" stroke="#ff8a80"></line><polyline points="6,96 40,90 74,100 108,94 142,110 176,118 210,126 244,138 278,144 312,150 352,156" fill="none" stroke="#c9d4e3" stroke-width="1.8"></polyline></svg>
          <p class="note">One finger scrolls the page; two fingers pan and zoom. Opened by you; nothing loads before.</p>
        </div>
      </sc-if>''')
s = s.replace('.foot{margin-top:auto;', '.sheet{margin-top:10px;background:#11161d;border:1px solid #3a4352;border-radius:10px;padding:10px}\n.sheet svg{width:100%;height:auto;display:block}\n.foot{margin-top:auto;')
s = s.replace("this.state = { tab: 'trades', open: '' };", "this.state = { tab: 'trades', open: '', chart: false };")
s = s.replace("      openCrit: function () { self.setState({ open: 'P1' }); },",
              "      openCrit: function () { self.setState({ open: 'P1', chart: false }); },\n      chartOpen: st.chart, openChart: function () { self.setState({ chart: true }); }, closeChart: function () { self.setState({ chart: false }); },")
s = s.replace("open: function () { self.setState({ open: r.id }); } };", "open: function () { self.setState({ open: r.id, chart: false }); } };")
s = s.replace("      close: function () { self.setState({ open: '' }); },", "      close: function () { self.setState({ open: '', chart: false }); },")
open(p, 'w', encoding='utf-8').write(s)
print('desk phone', 'openChart' in s)

# ---- PT Main: price path card -> on-demand drawer
p = os.path.join(R, 'pt-design', 'project', 'Main.dc.html')
s = open(p, encoding='utf-8').read()
a = s.index('          <div class="card"><h3>Price path')
b = s.index('<div class="card"><h3>Events of this trade', a)
card = s[a:b]
s = s[:a] + s[b:]
s = s.replace('  <div class="foot"><span>DEMO DATA · illustrative prices, charges', '''  <sc-if value="{{chartOpen}}" hint-placeholder-val="{{false}}">
    <div class="drawer" role="dialog" aria-modal="false" aria-label="Chart of the selected trade">
''' + card + '''      <div class="drawer-foot"><span>Reference only. Nothing loads until you open it. Esc closes.</span><button type="button" class="btn" onClick="{{closeChart}}">Close chart</button></div>
    </div>
  </sc-if>
  <div class="foot"><span>DEMO DATA · illustrative prices, charges''', 1)
s = s.replace('.foot{margin-top:12px;', '''.drawer{position:fixed;top:0;right:0;bottom:0;width:min(720px,100%);background:#11161d;border-left:1px solid #3a4352;padding:14px;overflow:auto;z-index:20;display:flex;flex-direction:column;gap:10px}
.drawer-foot{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;font-size:12px;color:var(--dim)}
.foot{margin-top:12px;''', 1)
s = s.replace('.body{display:grid;grid-template-columns:minmax(0,1fr) minmax(300px,40%);', '.body{display:grid;grid-template-columns:minmax(0,1fr) minmax(260px,32%);')
s = s.replace('''        <div class="acts">
          <button type="button" class="btn" onClick="{{copy}}"''', '''        <div class="acts">
          <button type="button" class="btn" onClick="{{openChart}}" aria-keyshortcuts="F">Open chart (F)</button>
          <button type="button" class="btn" onClick="{{copy}}"''', 1)
s = s.replace("status: '', stopSaved: false, period: 'month' };", "status: '', stopSaved: false, period: 'month', chartOpen: false };")
s = s.replace("      filters: filters, lanes: lanes,", "      chartOpen: st.chartOpen, openChart: function () { put({ chartOpen: true }); }, closeChart: function () { put({ chartOpen: false }); },\n      filters: filters, lanes: lanes,", 1)
open(p, 'w', encoding='utf-8').write(s)
print('pt main', 'drawer' in s)
