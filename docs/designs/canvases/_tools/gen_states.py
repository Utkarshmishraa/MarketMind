"""Writes States.dc.html boards from content (lifecycles + state tiles), same look as the desk States board."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the canvases folder (same as ds_build.ROOT)

TEMPLATE = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>__TITLE__</title><script src="./support.js"></script></head><body><x-dc><helmet><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&amp;family=IBM+Plex+Sans:wght@400;500;600;700&amp;display=swap"></link><style>
body{margin:0;background:#0e1116;color:#e7eaef;font-family:"IBM Plex Sans",system-ui,sans-serif;font-size:13px;line-height:1.4}
*{box-sizing:border-box}
:root{--crit:#ff8a80;--crit-bg:#3b1c1e;--act:#f2b544;--act-bg:#33290f;--dec:#c9b3ff;--dec-bg:#241a3a;--info:#9aa9bd;--ok:#7fd8b4;--mu:#a9b2bf;--dim:#8f99a8;--line:#2b3340}
.wrap{max-width:1440px;margin:0 auto;padding:18px 16px 24px}
h1{font-size:19px;margin:0 0 4px}
h2{font-size:14px;letter-spacing:.06em;color:var(--dim);text-transform:uppercase;margin:22px 0 10px}
.sub{color:var(--mu);margin:0;max-width:1000px}
.demo{display:inline-block;background:#f2d16b;color:#1a1300;font-weight:700;font-size:11px;letter-spacing:.05em;border-radius:999px;padding:1px 8px;margin-left:8px;vertical-align:middle}
.lane{background:#151a21;border:1px solid var(--line);border-radius:10px;padding:12px;margin-bottom:10px}
.lane h3{margin:0 0 8px;font-size:14px}
.lane h3 span{color:var(--mu);font-weight:400;font-size:12.5px;margin-left:8px}
.path{display:flex;flex-wrap:wrap;align-items:stretch;gap:6px}
.st{background:#1b212a;border:1px solid var(--line);border-radius:8px;padding:6px 9px;min-width:118px;max-width:210px}
.st b{display:block;font-family:"IBM Plex Mono",monospace;font-size:11.5px}
.st span{display:block;font-size:12px;color:var(--mu)}
.st.k-crit{border-color:#7a3236;background:#21181b}.st.k-crit b{color:var(--crit)}
.st.k-act{border-color:#5f4a1e}.st.k-act b{color:var(--act)}
.st.k-dec{border-color:#8a74c9}.st.k-dec b{color:var(--dec)}
.st.k-ok b{color:var(--ok)}
.st.k-end{border-style:dashed}.st.k-end b{color:var(--dim)}
.arr{align-self:center;color:#6b7686;font-family:"IBM Plex Mono",monospace}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}
.tile{background:#151a21;border:1px solid var(--line);border-radius:10px;overflow:hidden;display:flex;flex-direction:column}
.th{padding:8px 12px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:center;gap:8px}
.chip{font-size:11px;font-weight:700;letter-spacing:.05em;border-radius:4px;padding:1px 6px;white-space:nowrap}
.t-crit{color:var(--crit);background:var(--crit-bg)}.t-act{color:var(--act);background:var(--act-bg)}.t-dec{color:var(--dec);background:var(--dec-bg)}.t-info{color:var(--info);background:#1e2530}.t-ok{color:var(--ok);background:#13302a}.t-mute{color:var(--dim);background:#1b2028}
.mock{padding:10px 12px;flex:1}
.strip{font-family:"IBM Plex Mono",monospace;font-size:11.5px;color:var(--mu);border:1px solid var(--line);border-radius:6px;padding:5px 8px;margin-bottom:8px}
.msg{border-radius:6px;padding:8px 10px;font-size:12.5px}
.msg.amber{background:#2d2611;border:1px solid #6d5a1d;color:#f7e3a3}
.msg.red{background:var(--crit-bg);border:1px solid #7a3236;color:#ffd9d5}
.msg.grey{background:#1b212a;border:1px dashed #3a4352;color:var(--mu)}
.msg.hatch{background:repeating-linear-gradient(135deg,#2d2611 0 10px,#241f0e 10px 20px);border:1px solid #6d5a1d;color:#f7e3a3}
.msg.blue{background:var(--dec-bg);border:1px solid #8a74c9;color:#ece6ff}
.rule{padding:8px 12px;border-top:1px solid var(--line);font-size:12px;color:var(--dim)}
</style></helmet>
<div class="wrap">
  <h1>__H1__<span class="demo">DEMO DATA</span></h1>
  <p class="sub">__INTRO__</p>
  <h2>__LANES_TITLE__</h2>
  <sc-for list="{{lanes}}" as="ln" hint-placeholder-count="3">
    <div class="lane"><h3>{{ln.title}}<span>{{ln.note}}</span></h3>
      <div class="path"><sc-for list="{{ln.items}}" as="s" hint-placeholder-count="5"><div class="{{s.cls}}"><b>{{s.code}}</b><span>{{s.ui}}</span></div><sc-if value="{{s.arrow}}" hint-placeholder-val="{{true}}"><span class="arr" aria-hidden="true">-&gt;</span></sc-if></sc-for></div>
    </div>
  </sc-for>
  <h2>__TILES_TITLE__</h2>
  <div class="tiles"><sc-for list="{{tiles}}" as="t" hint-placeholder-count="6">
    <div class="tile"><div class="th"><b>{{t.title}}</b><span class="{{t.chipCls}}">{{t.chip}}</span></div><div class="mock"><div class="strip">{{t.strip}}</div><div class="{{t.msgCls}}">{{t.msg}}</div></div><div class="rule">{{t.rule}}</div></div>
  </sc-for></div>
</div>
</x-dc><script type="text/x-dc" data-dc-script data-props='{"$preview":{"width":1440,"height":1300}}'>class Component extends DCLogic {
  renderVals() {
    var D = __DATA__;
    return {
      lanes: D.lanes.map(function (l) { return { title: l[0], note: l[1], items: l[3].map(function (s, i) { return { code: s[0], ui: s[1], cls: 'st k-' + s[2], arrow: l[2] && i < l[3].length - 1 }; }) }; }),
      tiles: D.tiles.map(function (t) { return { title: t[0], chip: t[1], chipCls: 'chip ' + t[2], strip: t[3], msgCls: 'msg ' + t[4], msg: t[5], rule: t[6] }; })
    };
  }
}</script></body></html>
'''


def write(folder, c):
    html = (TEMPLATE.replace('__TITLE__', c['title']).replace('__H1__', c['h1']).replace('__INTRO__', c['intro'])
            .replace('__LANES_TITLE__', c['lanes_title']).replace('__TILES_TITLE__', c['tiles_title'])
            .replace('__DATA__', json.dumps({'lanes': c['lanes'], 'tiles': c['tiles']}, ensure_ascii=False)))
    out = os.path.join(ROOT, folder, 'project', 'States.dc.html')
    open(out, 'w', encoding='utf-8').write(html)
    print('wrote', out)


PT = {
    'title': 'Trades states', 'h1': 'Personal trades: lifecycle, discipline flags and data states',
    'intro': 'Every trade state, every outcome class the Tracker records, the factual discipline flags (shown, never blocking) and the honest data states. Unknown is never zero.',
    'lanes_title': 'Lifecycles and classes',
    'lanes': [
        ['Open trade (Kite fills via the Tracker)', 'keyed by position (leg); newest entry first', True,
         [['OPEN', 'P&L from fills, gross, with age', 'ok'], ['STOP NEAR', 'ACTION chip', 'act'], ['EARLY EXIT', 'ACTION, "review, not a stop"', 'act'], ['T1 HIT', 'ACTION, plan rule', 'act'], ['STOP REACHED', 'CRITICAL', 'crit'], ['CLOSING', 'grey 60 s', 'end'], ['CLOSED', 'net after charges, R, review', 'end']]],
        ['Outcome class (Tracker, first touch)', 'written at the close, never edited later', False,
         [['T1_BEFORE_STOP', 'target 1 touched first', 'ok'], ['STOP_FIRST', 'stop touched first', 'crit'], ['NEITHER', 'closed before either', 'end'], ['NO_STOP_RECORDED', 'R unknown, reason shown', 'act']]],
        ['Discipline flags (factual, from your fills; nothing is blocked)', 'shown on the trade and counted in "What to fix"', False,
         [['CHASED', 'fill more than 10% above the idea entry (risk.yaml chase limit)', 'act'], ['ADDED WHILE LOSING', 'a second buy below your average (averaging down)', 'act'], ['STOP MOVED AWAY', 'your stop changed away from price', 'act'], ['EXIT PAST STOP', 'closed below -1.1 R', 'crit'], ['SOON AFTER A LOSS', 'entry within minutes of a losing exit, bigger size', 'act'], ['TRADE N TODAY', 'count vs your plan (advisory)', 'end']]],
        ['Stop source', 'which stop R uses', False,
         [['MIA RULE', 'levels at entry from the linked idea', 'ok'], ['YOURS', 'set with "Set my stop"', 'ok'], ['NONE', 'R unknown, never imputed', 'act']]],
    ],
    'tiles_title': 'Empty, stale, unavailable and special states',
    'tiles': [
        ['No open trades', 'EMPTY', 't-info', 'Open now · 0', 'grey', 'No open positions in the Kite account. Either nothing is open, or Kite is not logged in on this machine (Settings).', 'Never "all clear" while Kite is logged out.'],
        ['Kite not logged in', 'NO DATA', 't-act', 'Zerodha: session expired since 08:55', 'amber', 'Fills and prices cannot be read. Closed trades from earlier imports still show. Log in on the live machine.', 'Dev machine: normal, it never logs in.'],
        ['Tracker unreachable', 'UNKNOWN', 't-act', 'Trades unknown since 11:38', 'amber', 'The last known rows stay with an amber frame; P&L is marked "as of 11:38".', 'Never shown as no trades.'],
        ['Price stale', 'STALE', 't-act', 'LTP 182.40 · as of 11:41:10 (2 min 10 s)', 'amber', 'Open P&L and R so far are greyed "as of 11:41:10"; stop and target alerts are paused until prices return.', 'Stale after monitoring.quote_stale_seconds (120 s). Age always next to the price.'],
        ['Net unknown', 'UNKNOWN', 't-act', 'Net: unknown', 'grey', 'Charges could not be modelled for this leg (no fills for one side). Gross is shown; net metrics exclude it.', 'Counted in "without net P&L".'],
        ['Late F&O fill 15:35', 'F&O TO 15:40', 't-info', 'Fill 15:35 · NIFTY option', 'blue', 'Options trade to 15:40 since 3 Aug 2026. The fill is a valid trade, not an error.', 'RULES-VERIFICATION RV-005 (Tracker window fix).'],
        ['Partial exit, still open', 'PARTIAL', 't-info', 'held 1 of 2 lots · realised +₹420.00 gross · open +₹210.00 gross', 'blue', 'A leg runs flat to flat (fills_basis.py), so the realised part sits inside an open leg; the strip counts it in "Realised today (incl. partial exits)". Each exit order costs Rs 20 + GST.', '05 trading-domain section 9.'],
        ['Plan exit 15:15 reached', 'TIME EXIT', 't-crit', 'MIS · open at 15:15', 'red', 'CRITICAL on a trade still open at the plan exit (D-001, T-400 H7). From 14:55: "plan exit 15:15 · Zerodha MIS square-off 15:26 · F&O close 15:40".', 'Zerodha support "intraday auto square-off timings", read 6 Oct 2026 (W4-EXPERT P9).'],
        ['Closed by the broker square-off', 'SQUARED OFF', 't-act', 'exit 15:26 · RMS', 'amber', 'Fact on the trade: "exit by broker square-off". Net reads "charges model may be incomplete" until the RMS square-off charge is verified on zerodha.com/charges and added to costs.yaml.', 'T-400 Z2 (to verify).'],
        ['Expires today', 'EXPIRES TODAY', 't-act', 'NIFTY weekly · Tue 13 Oct', 'amber', 'Countdown to the plan exit. Stock options carry the physical-settlement note if held to expiry (R-16).', 'Holiday Tuesday: the previous trading day (20 Oct 2026 → Mon 19 Oct).'],
        ['Reconcile pending or different', 'RECONCILE', 't-act', '07 Oct: tradebook after the close · 05 Oct: 1 unmatched, ₹20.00 charges difference', 'amber', 'Fills are matched against the Console tradebook by trade id, qty and price; modelled charges against the contract note. Differences are shown, never corrected.', 'T-376.'],
        ['Carried overnight', 'CARRIED', 't-act', 'Opened 06 Oct · still open', 'amber', 'Intraday-only is the product default (D-001). A carried position shows its first-seen date and sits under a "carried" divider.', 'Shown, not judged.'],
        ['Small sample', 'n < 20', 't-mute', 'Win rate: needs n 20 (have 9)', 'grey', 'Rates and expectancy show "needs n 20" instead of a number below the minimum sample.', 'analytics.py minimum samples.'],
        ['Empty range', 'NO TRADES', 't-info', '01 Sep - 07 Sep', 'grey', 'No trades recorded in this range. An empty day is "no trades recorded", not a confirmed zero.', 'Import the Console tradebook for older history.'],
        ['Manual record', 'MANUAL', 't-info', 'Journal · 1 record', 'blue', 'Trades outside this Kite account. Labelled MANUAL; never mixed into Kite figures or limits.', 'T-166.'],
        ['TEST / DEMO', 'DEMO', 't-act', 'DEMO DATA', 'hatch', 'Hatched frame, every number labelled; never in your real totals.', ''],
        ['Phone / LAN', 'READ-ONLY', 't-info', 'Read-only (LAN)', 'blue', 'Everything visible; Set my stop, notes and import are done on the desk PC.', 'Remote writes get HTTP 403.'],
    ],
}

MI = {
    'title': 'Insight states', 'h1': 'Market insight: data states and honest labels',
    'intro': 'Insight is Kite-derived and changes every few seconds. Every number carries its source, window and age; anything missing says why. The context band never pretends to be a signal.',
    'lanes_title': 'Data lifecycle and readings',
    'lanes': [
        ['Data state of a panel', 'from the Insight data service :8004', True,
         [['LIVE', 'source KITE_LIVE, age under the one shared stale limit (band and desk card)', 'ok'], ['STALE', 'older than that limit: amber, age shown', 'act'], ['FROZEN', 'index spot 15:15-15:35 (closing auction); NIFTY FUT as a labelled proxy', 'act'], ['CLOSED', 'last snapshot, time shown', 'end'], ['UNAVAILABLE', 'service or field missing, reason shown', 'crit']]],
        ['OI build-up class (per strike, vs the previous session, as the service classes it)', 'counts per side shown; consistent with, never proof', False,
         [['LONG BUILD-UP', 'price up, OI up', 'ok'], ['SHORT BUILD-UP', 'price down, OI up', 'act'], ['SHORT COVERING', 'price up, OI down', 'ok'], ['LONG UNWINDING', 'price down, OI down', 'act'], ['UNCLASSIFIED', 'below the materiality threshold', 'end']]],
        ['Rule readings', 'never a recommendation', False,
         [['RULE MATCH (UNVALIDATED)', 'a rule condition is met', 'dec'], ['NO RULE MET', 'with the reason', 'end'], ['SCORE (UNCALIBRATED)', '0-100, not a probability', 'end'], ['AGREEMENT INDEX', 'how one-sided readings are', 'end']]],
    ],
    'tiles_title': 'States of the page',
    'tiles': [
        ['Pre-open 09:00-09:15', 'PRE-OPEN', 't-info', 'PRE-OPEN · 09:10 IST', 'blue', 'All option data is dated previous session (06 Oct); options have no pre-open. Previous-day high/low/close, the event flag and the expiry flag are shown.', 'India VIX before 09:15: UNVERIFIED (NSE VIX methodology to confirm, D-004).'],
        ['Opening minutes 09:15-09:30', 'OI CHANGE LOADING', 't-act', 'OPEN · 09:16 · oi_change_status LOADING', 'amber', 'OI change is measured vs the previous session OI; until that snapshot loads, classes read LOADING, never guessed.', 'options.py oi_change_status.'],
        ['Data stale', 'STALE', 't-act', 'KITE_LIVE · last snapshot 11:39:40 (2 min 20 s)', 'amber', 'Every number dims to amber with its age; the band and the desk card use one shared stale limit, so they turn stale together.', 'One threshold for the shared builder (today 120 s in labels.js vs 180 s in market_context.yaml: to unify).'],
        ['Spot frozen after 15:15', 'SPOT FROZEN', 't-act', 'NIFTY spot frozen 15:15 · NIFTY FUT 25,196.40 (proxy) · options to 15:40', 'amber', 'Spot-based values (spot vs strike, ATM, IV, delta) are UNAVAILABLE 15:15-15:35; OI and premiums stay live. The expiring series settles on the 15:30 index close.', 'session_schedule.yaml; RV-003.'],
        ['Expiry Tuesday', 'EXPIRY DAY', 't-act', 'NIFTY weekly expires today · Tue 13 Oct', 'amber', 'OI on the expiring series is extinguished at settlement and often builds intraday from same-day writing. The next series is shown alongside; the page never switches series by itself.', 'Next weekly Mon 19 Oct (20 Oct holiday, NSE/FAOP/68747).'],
        ['Service down', 'UNAVAILABLE', 't-crit', 'Insight data :8004 not answering', 'red', 'Context band: UNAVAILABLE with the reason. The Orchestrator case file shows "Market context unavailable"; nothing is inferred.', 'Never filled with defaults.'],
        ['Field not provided', 'n/a', 't-mute', 'MAVG line: not available', 'grey', 'Fields the service does not send say so, by name.', 'Field checklist test.'],
        ['Index not in pair', 'SELECT', 't-info', 'FINNIFTY & MIDCAP', 'blue', 'Switching the pair keeps the open question and the strike window.', ''],
        ['Paper bot tab', 'NOT APPLICABLE', 't-mute', 'Smart trade bot (paper)', 'grey', 'The original Insight paper bot is reference only: MarketMind never trades. Kept under Reference.', ''],
        ['Market closed', 'CLOSED', 't-mute', 'CLOSED · last snapshot 15:40', 'grey', 'Historical mode opens; the date is always shown.', ''],
        ['DEMO / replay', 'DEMO', 't-act', 'DEMO DATA', 'hatch', 'Hatched; never mixed with live.', ''],
        ['Phone / LAN', 'READ-ONLY', 't-info', 'Read-only (LAN)', 'blue', 'Context band and answer cards first; detail tables scroll inside their card.', ''],
    ],
}

if __name__ == '__main__':
    which = sys.argv[1:] or ['pt', 'mi']
    if 'pt' in which:
        write('personal-trades', PT)
    if 'mi' in which:
        write('market-insight', MI)
