const fs=require("fs");const p="scripts/session_report.py";let s=fs.readFileSync(p,"utf8");
const a='          "not the data)._", ""]\n    return "\n".join(L)';
if(s.split(a).length!==2) throw new Error("nomatch");
const b='          "not the data)._", ""]\n'+
'    # T-293 reporting baseline: appended last on purpose; the text comes from replay_lab/baseline.py via the scoreboard\n'+
'    L += ["## Reporting baseline", "",\n'+
'          "A T1 / accuracy figure is only meaningful next to its sample size, what no skill would score on the same "\n'+
'          "stop/target geometry and the break-even rate after costs. Below the minimum n the rate is withheld. "\n'+
'          "Reporting only: no rule or threshold is derived from this.", ""]\n'+
'    if sb.get("ran"):\n'+
'        for r in sb["rows"]:\n'+
'            b = r.get("baseline")\n'+
'            L.append(f"- {r[\'system\']}: " + (b["text"] if b else "no labelled trades, nothing to report"))\n'+
'    else:\n'+
'        L.append("- Not measured: the scoreboard did not run, so no accuracy figure is reported.")\n'+
'    L += [""]\n'+
'    return "\n".join(L)';
fs.writeFileSync(p,s.replace(a,()=>b));
