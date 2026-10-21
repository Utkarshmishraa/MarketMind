'use client';
import { useState } from 'react';

export default function MetricHelp({ meaning, owner, action }) {
  const [open,setOpen]=useState(false);
  return <span className="metric-help"><button type="button" aria-label="Explain this information" aria-expanded={open} onClick={()=>setOpen(!open)} onKeyDown={e=>{if(e.key==='Escape')setOpen(false);}}>?</button>{open&&<span className="metric-help-popover" role="note"><strong>What it means for you</strong><span>{meaning}</span><strong>Where it comes from</strong><span>{owner}</span>{action ? <span>{action}</span> : null}<button type="button" onClick={()=>setOpen(false)}>Close</button></span>}</span>;
}
