"""Shared artboard builder: the MarketMind design-system base CSS (from docs/designs/design-system/tokens.json) plus a
page() helper that wraps a body and a Component script into a complete .dc.html file."""
import json
import os

# Output root: docs/designs/canvases/<folder>/project (this file lives in canvases/_tools). Page scripts may override.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = 'https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&amp;family=IBM+Plex+Sans:wght@400;500;600;700&amp;display=swap'

BASE_CSS = r'''
body{margin:0;background:var(--bg);color:var(--tx);font-family:"IBM Plex Sans",system-ui,sans-serif;font-size:14px;line-height:1.42}
*{box-sizing:border-box}
:root{--bg:#0e1116;--s1:#151a21;--s2:#1b212a;--s3:#232a35;--plot:#12161c;--line:#2b3340;--line2:#6e7887;--tx:#e7eaef;--mu:#a9b2bf;--dim:#8f99a8;--focus:#f6f0a0;--pri:#1f4f7a;--priL:#2f6da3;--onpri:#fff;--up:#79b8ff;--down:#f0883e;--crit:#ff8a80;--critBg:#3b1c1e;--critL:#7a3236;--act:#f2b544;--actBg:#33290f;--actL:#5f4a1e;--dec:#c9b3ff;--decBg:#241a3a;--decL:#8a74c9;--sel:#e7eaef;--dis:#8f99a8;--info:#9aa9bd;--infoBg:#1e2530;--ok:#7fd8b4;--okBg:#13302a;--learn:#bfe9d8;--learnBg:#132620;--learnL:#23463b;--demo:#f2d16b;--onDemo:#1a1300;--tA:#2d2611;--tB:#241f0e;--tT:#f7e3a3}
.light{--bg:#f6f7f9;--s1:#ffffff;--s2:#f0f2f5;--s3:#e6e9ee;--plot:#fbfcfd;--line:#d5dae1;--line2:#7d8795;--tx:#161b22;--mu:#4a5462;--dim:#5f6977;--focus:#161b22;--pri:#1f5f99;--priL:#174a78;--up:#1f5f99;--down:#944308;--crit:#b3261e;--critBg:#fde8e6;--critL:#e6a29c;--act:#8a5a00;--actBg:#fdf1d8;--actL:#e3c27a;--dec:#5b34a3;--decBg:#ece6fa;--decL:#8a74c9;--sel:#161b22;--dis:#5f6977;--info:#4c5b70;--infoBg:#eef1f5;--ok:#1d6b4f;--okBg:#e0f3ea;--learn:#17543f;--learnBg:#e4f4ec;--learnL:#a8d8c2;--tA:#fbf0cc;--tB:#f6e7b4;--tT:#5c4300;background:var(--bg);color:var(--tx)}
.num,.mono{font-family:"IBM Plex Mono",ui-monospace,monospace;font-variant-numeric:tabular-nums}
button,a,input,select,textarea{font:inherit;color:inherit}
button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,summary:focus-visible,[tabindex]:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.up{color:var(--up)}.down{color:var(--down)}.flat{color:var(--mu)}.c-crit{color:var(--crit)}.c-act{color:var(--act)}.c-ok{color:var(--ok)}.c-dec{color:var(--dec)}.c-mu{color:var(--mu)}.c-dim{color:var(--dim)}
.page{max-width:1880px;margin:0 auto;padding:10px 16px 18px}
.strip{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:8px 12px}
.strip .grow,.spacer{flex:1 1 auto}
.pill{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);border-radius:999px;padding:2px 10px;font-size:12px;color:var(--mu);background:var(--s2);white-space:nowrap}
.pill .dot{width:7px;height:7px;border-radius:50%;background:var(--ok)}
.pill .dot.stale{background:var(--act)}.pill .dot.bad{background:var(--crit)}
.pill-btn{cursor:pointer;min-height:32px;border-color:var(--line2);color:var(--tx)}.pill-btn:hover{color:var(--tx);background:var(--s3)}
.pill.demo{color:var(--onDemo);background:var(--demo);border-color:var(--onDemo);font-weight:700;letter-spacing:.04em}
.pill.ro{color:var(--dec);border-color:var(--decL)}
.learnbtn[aria-pressed="true"]{background:var(--learnBg);border-color:var(--learnL);color:var(--learn)}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden;flex-wrap:wrap}
.seg{border-color:var(--line2)}
.seg button{background:var(--s2);color:var(--mu);border:0;padding:5px 11px;cursor:pointer;font-size:12.5px;min-height:32px}
.seg button[aria-pressed="true"]::before,.chip[aria-pressed="true"]::before{content:"\2713\00a0";}
.seg button[aria-pressed="true"]{background:var(--s3);color:var(--tx);font-weight:600}
.btn{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);background:var(--s2);color:var(--tx);border-radius:6px;padding:6px 12px;cursor:pointer;text-decoration:none;font-size:13px;min-height:32px}
.btn:hover{background:var(--s3)}
.btn svg{width:15px;height:15px}
.btn-pri{background:var(--pri);border-color:var(--priL);color:var(--onpri)}
.btn-neg{background:transparent;border-color:var(--critL);color:var(--crit)}
.btn-crit{background:var(--critBg);border-color:var(--critL);color:var(--crit)}
.btn-off{cursor:not-allowed;border-style:dashed;border-color:var(--line2);color:var(--dis)}
.btn-ghost{background:transparent}
.tag{font-size:11px;letter-spacing:.05em;font-weight:700;border-radius:4px;padding:1px 6px;white-space:nowrap;display:inline-block}
.t-crit{color:var(--crit);background:var(--critBg)}.t-act{color:var(--act);background:var(--actBg)}.t-dec{color:var(--dec);background:var(--decBg)}.t-info{color:var(--info);background:var(--infoBg)}.t-ok{color:var(--ok);background:var(--okBg)}.t-mute{color:var(--dim);background:var(--s2)}.t-demo{color:var(--onDemo);background:var(--demo)}
.t-out{border:1px solid currentColor;background:transparent}
.g{display:inline-block;width:10px;height:10px;flex:none}
.g-crit{background:var(--crit);border-radius:1px}
.g-act{width:0;height:0;border-left:6px solid transparent;border-right:6px solid transparent;border-bottom:10px solid var(--act)}
.g-dec{border:2px solid var(--dec);transform:rotate(45deg);width:9px;height:9px}
.g-info{border:2px solid var(--info);border-radius:50%}
.g-none{border:1px dashed var(--line2);border-radius:50%}
.g-acked{border:2px solid var(--dim);border-radius:2px}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{min-height:32px;border:1px solid var(--line2);background:var(--s2);color:var(--mu);border-radius:999px;padding:3px 10px;font-size:12px;cursor:pointer;display:inline-flex;gap:6px;align-items:center}
.chip[aria-pressed="true"]{background:var(--s3);color:var(--tx);border-color:var(--line2);font-weight:600}
.card{background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:10px 12px;min-width:0}
.card.inset{background:var(--s2)}
.card h3,.panel-h{margin:0 0 8px;font-size:11.5px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;font-weight:600;display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.card h3 .grow{flex:1}
.from{text-transform:none;letter-spacing:0;font-weight:400;font-size:11.5px;color:var(--dim)}
.kv{margin:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:6px 14px}
.kv>div{display:flex;flex-direction:column;min-width:0}
.kv dt{font-size:11.5px;color:var(--dim)}
.kv dd{margin:0;font-family:"IBM Plex Mono",monospace;font-variant-numeric:tabular-nums;font-size:13px;overflow-wrap:anywhere}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:8px}
.kpi{background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:7px 10px;min-width:0}
.kpi span{display:block;font-size:11px;color:var(--dim);letter-spacing:.04em}
.kpi b{display:block;font-family:"IBM Plex Mono",monospace;font-variant-numeric:tabular-nums;font-size:16px;font-weight:600}
.kpi small{display:block;font-size:11.5px;color:var(--mu)}
.tbl{width:100%;border-collapse:collapse;font-size:12.5px}
.tbl th,.tbl td{padding:6px 8px;border-top:1px solid var(--line);text-align:left;vertical-align:top}
.tbl th{font-size:11px;color:var(--dim);font-weight:600;letter-spacing:.04em;border-top:0;background:var(--s2)}
.tbl td.n,.tbl th.n{text-align:right;font-family:"IBM Plex Mono",monospace;font-variant-numeric:tabular-nums;white-space:nowrap}
.tbl tr.sel td{background:var(--s3)}
.tbl tr.sel td:first-child{box-shadow:inset 3px 0 0 var(--sel)}
.wrapx{overflow-x:auto}
.row{display:grid;grid-template-columns:14px minmax(0,1fr) auto;gap:8px;align-items:center;width:100%;text-align:left;background:transparent;border:0;border-top:1px solid var(--line);color:var(--tx);padding:7px 12px;cursor:pointer;min-height:52px}
.row:hover{background:var(--s2)}
.row.is-sel{background:var(--s3);box-shadow:inset 0 0 0 2px var(--sel)}
.r-main{min-width:0;display:flex;flex-direction:column}
.r-name{font-weight:600;font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.r-sub{font-size:12px;color:var(--mu);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.r-side{display:flex;flex-direction:column;align-items:flex-end;gap:2px}
.r-metric{font-family:"IBM Plex Mono",monospace;font-variant-numeric:tabular-nums;font-weight:600;font-size:13px}
.lanehead{display:flex;justify-content:space-between;padding:8px 12px 4px;font-size:11.5px;letter-spacing:.07em;color:var(--dim);font-weight:600;text-transform:uppercase}
.step{background:var(--s2);border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.step.st-now{border-color:var(--critL);background:var(--critBg)}.step.st-warn{border-color:var(--actL)}.step.st-dec{border-color:var(--decL)}.step.st-na{background:transparent;border-style:dashed}
.st-head{display:flex;align-items:center;gap:10px}
.st-n{font-family:"IBM Plex Mono",monospace;font-size:12px;width:22px;height:22px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;border:1px solid var(--line2);color:var(--mu);flex:none}
.st-head h3{margin:0;font-size:13.5px;font-weight:600}
.st-head .tag{margin-left:auto}
.banner{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;border-radius:8px;padding:8px 12px;border:1px solid;margin-top:8px}
.banner .grow{flex:1 1 260px}
.banner.crit{background:var(--critBg);border-color:var(--critL);color:var(--crit)}
.banner.warn{background:var(--actBg);border-color:var(--actL);color:var(--act)}
.banner.info{background:var(--decBg);border-color:var(--decL);color:var(--dec)}
.banner.test,.hatch{background:repeating-linear-gradient(135deg,var(--tA) 0 10px,var(--tB) 10px 20px);border-color:var(--actL);color:var(--tT)}
.banner strong{letter-spacing:.04em}
.why{background:transparent;border:1px solid var(--line2);color:var(--mu);border-radius:999px;font-size:11.5px;padding:0 9px;min-height:24px;min-width:24px;cursor:pointer;flex:none;text-transform:none;letter-spacing:0;font-weight:400}
.why:hover,.why[aria-expanded="true"]{color:var(--tx)}
.whytext{margin:8px 0 0;font-size:12.5px;color:var(--tx);background:var(--decBg);border:1px solid var(--decL);border-radius:6px;padding:7px 10px}
.learnline{margin:6px 0 0;font-size:12.5px;color:var(--learn);background:var(--learnBg);border:1px solid var(--learnL);border-radius:6px;padding:6px 10px}
.term{background:none;border:0;padding:0;border-bottom:1px dotted var(--info);cursor:help}
.gchip{background:var(--s2);border:1px dashed var(--line2);color:var(--mu);border-radius:999px;padding:2px 9px;font-size:12px;cursor:help}
.pop{margin-top:10px;background:var(--s2);border:1px solid var(--decL);border-radius:8px;padding:10px 12px;display:grid;gap:4px;position:relative;box-shadow:0 6px 18px rgba(0,0,0,.35)}
.pop h4{margin:0;font-size:13.5px;padding-right:60px}
.pop p{margin:0;font-size:12.5px}
.pop .src{font-size:11.5px;color:var(--dim);font-family:"IBM Plex Mono",monospace}
.pop .x{position:absolute;top:6px;right:6px}
.tour{margin-top:8px;display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;background:var(--decBg);border:1px solid var(--decL);border-radius:8px;padding:8px 12px;color:var(--tx)}
.tour .grow{flex:1 1 300px}
.drawer{position:fixed;top:0;right:0;bottom:0;width:min(760px,100%);background:var(--s1);border-left:1px solid var(--line2);padding:14px;overflow:auto;z-index:20;display:flex;flex-direction:column;gap:10px;box-shadow:0 16px 48px rgba(0,0,0,.55)}
.drawer svg{width:100%;height:auto;display:block}
.drawer-foot{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;font-size:12px;color:var(--dim)}
.ondemand{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;border:1px dashed var(--line2);border-radius:6px;padding:8px 10px;font-size:12.5px;color:var(--mu)}
.empty{border:1px dashed var(--line2);border-radius:8px;padding:14px;color:var(--mu);font-size:13px}
.empty b{display:block;color:var(--tx);margin-bottom:4px}
.note{margin:6px 0 0;font-size:12px;color:var(--dim)}
.foot{margin-top:12px;color:var(--dim);font-size:12px;display:flex;flex-wrap:wrap;gap:6px 18px}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.stack{display:flex;flex-direction:column;gap:12px;min-width:0}
.split{display:grid;grid-template-columns:minmax(280px,360px) minmax(0,1fr);gap:12px;align-items:start}
h1.pt{font-size:19px;margin:0}
kbd{font-family:"IBM Plex Mono",monospace;font-size:11px;border:1px solid var(--line2);border-bottom-width:2px;border-radius:4px;padding:0 5px;color:var(--mu);background:var(--s2)}
/* phone frame */
.app{max-width:430px;margin:0 auto;min-height:100vh;display:flex;flex-direction:column}
.ptop{position:sticky;top:0;z-index:2;background:var(--s1);border-bottom:1px solid var(--line);padding:8px 16px}
.ptabs{display:flex;gap:6px;padding:10px 16px 4px;overflow-x:auto}
.ptabs button{flex:1;min-width:84px;background:var(--s2);border:1px solid var(--line);color:var(--mu);border-radius:8px;min-height:44px;cursor:pointer}
.ptabs button[aria-pressed="true"]{background:var(--s3);color:var(--tx);font-weight:600;border-color:var(--line2)}
.plist{padding:6px 16px 16px;display:flex;flex-direction:column;gap:8px}
.pcard{display:block;width:100%;text-align:left;background:var(--s1);border:1px solid var(--line);border-radius:10px;padding:10px 12px;min-height:44px;cursor:pointer;color:var(--tx)}
.pfoot{margin-top:auto;padding:10px 16px;color:var(--dim);font-size:12px;border-top:1px solid var(--line)}
input,select,textarea{border:1px solid var(--line2)}
/* v1.1 additive (T-393 review 8 Oct): status vocabulary, state cues, targets. Nothing above changed meaning. */
.t-neutral{color:var(--mu);background:transparent;border:1px solid var(--line2)}
.t-adv{color:var(--mu);background:transparent;border:1px solid var(--line2)}
.t-enf{color:var(--ok);background:var(--okBg)}
.t-never{color:var(--crit);background:transparent;border:1px solid currentColor}
.t-notenf{color:var(--act);background:var(--actBg)}
.t-local{color:var(--ok);background:var(--okBg)}
.t-cloud{color:var(--act);background:var(--actBg)}
.t-hatch{color:var(--tT);background:repeating-linear-gradient(135deg,var(--tA) 0 6px,var(--tB) 6px 12px);border:1px solid var(--actL)}
.phase{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line2);border-radius:999px;padding:2px 10px;font-size:12px;font-weight:600;letter-spacing:.03em;white-space:nowrap;min-height:24px}
.phase.p-pre{color:var(--dec);background:var(--decBg);border-color:var(--decL)}.phase.p-open{color:var(--act);background:var(--actBg);border-color:var(--actL)}
.phase.p-cont{color:var(--ok);background:var(--okBg);border-color:var(--ok)}.phase.p-auct{color:var(--act);background:var(--actBg);border-color:var(--act)}
.phase.p-closed{color:var(--info);background:var(--infoBg)}.phase.p-unv{color:var(--crit);background:var(--critBg);border-color:var(--critL)}
.offwhy{font-size:12px;color:var(--mu)}
.zero{color:var(--mu)}
.btn-off{border-color:var(--line2)}
.chip[aria-pressed="true"],.seg button[aria-pressed="true"]{box-shadow:inset 0 -2px 0 var(--sel)}
.tbl tr.sel td{box-shadow:inset 0 2px 0 var(--sel),inset 0 -2px 0 var(--sel)}
.tbl tr.sel td:first-child{box-shadow:inset 3px 0 0 var(--sel),inset 0 2px 0 var(--sel),inset 0 -2px 0 var(--sel)}
.skip{position:absolute;left:8px;top:-60px;z-index:60;background:var(--s1);color:var(--tx);border:2px solid var(--focus);border-radius:6px;padding:8px 12px;text-decoration:none}
.skip:focus,.skip.shown{top:8px}
.tgt44{min-height:44px;min-width:44px}
@media (pointer:coarse){button,.btn,.chip,.pill-btn,.why,.seg button,a.btn,.nl,.skip{min-height:44px}}
@media (max-width:1100px){.grid3{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:780px){.split,.grid2,.grid3{grid-template-columns:minmax(0,1fr)}}
'''


def page(title, body, script, width=1440, height=900, extra_css=''):
    props = json.dumps({'$preview': {'width': width, 'height': height}})
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>' + title + '</title><script src="./support.js"></script></head><body><x-dc>'
            '<helmet><link rel="stylesheet" href="' + FONTS + '"></link><style>' + BASE_CSS + extra_css + '</style></helmet>\n'
            + body + '\n</x-dc><script type="text/x-dc" data-dc-script data-props=\'' + props + '\'>' + script + '</script></body></html>\n')


def write(folder, name, html):
    out = os.path.join(ROOT, folder, 'project', name)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, 'w', encoding='utf-8').write(html)
    print('wrote', folder + '/' + name)


def canvas(folder, title, boards, now='2026-10-08T06:00:00Z'):
    """boards: list of (name, x, y, w, h, title, interactive, expand)"""
    b = {}
    for name, x, y, w, h, t, inter, expand in boards:
        e = {'x': x, 'y': y, 'w': w, 'h': h, 'title': t}
        if expand:
            e['expand'] = 'fill'
        if inter:
            e['is_interactive'] = True
        b[name] = e
    data = {'v': 3, 'createdOnFiles': {'v': 1, 'at': now}, 'title': title, 'launch': {'view': 'canvas'}, 'pages': [],
            'boards': b, 'order': [x[0] for x in boards], 'notes': {}, 'designSystems': []}
    out = os.path.join(ROOT, folder, 'project', 'canvas.json')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(data, open(out, 'w', encoding='utf-8'), separators=(',', ':'))
    print('wrote', folder + '/canvas.json')


STD_BOARDS = lambda main_h=1000: [
    ('Main.dc.html', 0, 0, 1440, main_h, 'Desktop', True, True),
    ('Phone.dc.html', 1520, 0, 390, 844, 'Phone (LAN, read-only)', True, False),
    ('States.dc.html', 0, main_h + 120, 1440, 1300, 'States', False, False),
    ('Teaching.dc.html', 0, main_h + 1540, 1440, 1500, 'Teaching the user', True, False),
]
