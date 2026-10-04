'use client';
import { useEffect } from 'react';
import MetricHelp from './MetricHelp';

const PAGE = {
  '/development':['This local board shows recorded requirements, task ownership and review status. A passing test is not financial validation.','docs/PROJECT_TRACKER.md → development_workspace.py → DevelopmentBoard.jsx; local-only read model'],
  '/batches':['Job records show what ran and where evidence is missing. Worker availability alone does not mean a job succeeded.','Athena development_workspace.py reads existing scheduler/intake state; Orchestrator daily reports are fetched via its API'],
  '/news':['Reported news gives context for market moves. Check publication time and the original source; reported explanations are not proven causes or buy/sell instructions.','Athena knowledge_controller.py and news ingestion → app/news/page.jsx'],
  '/portfolio':['Your holdings and exposure are account information. A research signal is not an executed trade. Price freshness affects displayed unrealised results.','Athena portfolio insights APIs → app/portfolio/page.jsx; broker and market prices provide inputs'],
  '/backtesting':['Historical tests describe how a strategy behaved under its stated assumptions. Fees, fills, period and sample size affect the result.','Athena backtest_service.py → app/backtesting/page.jsx; deterministic Python calculations'],
  '/chat':['Answers should be supported by cited evidence or structured service data. Missing evidence should remain unavailable.','Athena grounded_research.py / rag_repository.py → app/chat/page.jsx'],
  '/settings':['Settings control connections and service behaviour. Connected credentials do not guarantee fresh market data.','Athena broker_controller.py and service configuration → app/settings/page.jsx'],
  '/dashboard':['Research conditions help you decide what to investigate. They are separate from approved trades and your actual broker fills.','Athena scanner and Orchestrator read-only APIs → SignalHeatmapDashboard.jsx'],
};

const TERMS=[
  [/vwap/i,'The average traded price weighted by volume. Price above or below it is context, not an entry instruction.'],
  [/\bema\b/i,'A moving average that gives recent prices more weight. Its period is the number of candles, so the timeframe matters.'],
  [/\brsi\b/i,'A 0–100 momentum measure. High or low values do not guarantee a reversal.'],
  [/supertrend/i,'A volatility-based trend line. It can reverse repeatedly in sideways markets and needs other evidence.'],
  [/atr|volatility/i,'How widely prices have been moving. Larger ranges can increase both opportunity and risk; this is not direction.'],
  [/unreal|current.*p&l/i,'Estimated gain or loss on an open holding using the latest available price. It is not money realised by closing the position.'],
  [/realised|realized/i,'Gain or loss attributed to closed exposure. Check whether fees and the full purchase cost are included.'],
  [/drawdown/i,'The decline from a previous peak in the measured result. Check the test period and whether costs were included.'],
  [/win rate|hit rate/i,'The proportion of evaluated outcomes counted as wins. Small samples, fees and the definition of a win can change its usefulness.'],
  [/gpu|vram/i,'Graphics processor usage or memory helps explain model capacity and speed. It does not measure trading skill.'],
  [/token|context/i,'Tokens are pieces of text processed by the model. Context capacity limits how much evidence it can examine at once.'],
  [/latency|inference/i,'Time taken to process a request. A fast response can still be based on missing or outdated evidence.'],
  [/volume|turnover/i,'Trading activity in shares or money. It describes participation and liquidity, not a guaranteed price move.'],
  [/history|daily record/i,'Saved opening, highest, lowest and closing prices for a time interval. Daily records summarise a full session rather than live intraday movement.'],
  [/stop|invalidation/i,'The planned boundary where a trade or its reasoning should be reviewed or ended. A planned stop does not guarantee a fill at that price.'],
];

export default function CardGuide({pathname}){
  const [meaning,owner]=PAGE[pathname] || ['Check the source, time and units before interpreting this information.',`Athena app${pathname}/page.jsx; inspect its API calls for the supplying service.`];
  useEffect(()=>{
    if(pathname==='/orchestrator')return;
    let timer;const original=new WeakMap();
    function collect(){
      const nodes=[...document.querySelectorAll('.content-wrap article, .content-wrap section, .content-wrap [class*="card"], .content-wrap [class*="panel"], .content-wrap th, .content-wrap dt, .content-wrap label')];
      for(const node of nodes){
        if(node.closest('.workspace-modal') || node.querySelector('.metric-help') || node.closest('.metric-help') || node.querySelector('section,article'))continue;
        if(!original.has(node))original.set(node,node.getAttribute('title') || '');
        const label=node.querySelector('h2,h3,[class*="cardLabel"]')?.textContent || node.textContent?.slice(0,120) || '';
        const specific=TERMS.find(([pattern])=>pattern.test(label))?.[1] || meaning;
        const title=[original.get(node),`What it means for you: ${specific}`,`Source & debugging: ${owner}`].filter(Boolean).join('\n\n');
        if(node.title!==title)node.title=title;
        node.setAttribute('aria-description',title);
      }
    }
    collect();const root=document.querySelector('.content-wrap');
    const observer=new MutationObserver(()=>{clearTimeout(timer);timer=setTimeout(collect,150);});
    observer.observe(root,{childList:true,subtree:true});
    return()=>{observer.disconnect();clearTimeout(timer);};
  },[pathname,meaning,owner]);
  return pathname==='/orchestrator'?null:<div className="page-learning-help"><MetricHelp meaning={meaning} owner={owner}/></div>;
}
