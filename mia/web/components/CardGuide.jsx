'use client';
import { useEffect, useState } from 'react';
import MetricHelp from './MetricHelp';
import {cardTooltip} from '../lib/card-guide';
import {orchestratorDashboardUrl} from '../lib/backend-transport';

const PAGE = {
  '/development':['This local board shows recorded requirements, task ownership and review status. A passing test is not financial validation.','The project board kept on this machine (read-only view).'],
  '/batches':['Job records show what ran and where evidence is missing. Worker availability alone does not mean a job succeeded.','MarketMind server job records and the Orchestrator daily reports (read-only).'],
  '/ai/news':['Reported news gives context for market moves. Check publication time and the original source; reported explanations are not proven causes or buy/sell instructions.','News collected by the MarketMind server from the configured feeds.'],
  '/portfolio':['Your holdings and exposure are account information. A research signal is not an executed trade. Price freshness affects displayed unrealised results.','Your holdings plus broker and market prices from the MarketMind server.'],
  '/backtesting':['Historical tests describe how a strategy behaved under its stated assumptions. Fees, fills, period and sample size affect the result.','Deterministic backtest calculations run by the MarketMind server.'],
  '/settings':['Settings control connections and service behaviour. Connected credentials do not guarantee fresh market data.','MarketMind server broker connection and service configuration.'],
  '/dashboard':['Research conditions help you decide what to investigate. They are separate from approved trades and your actual broker fills.','MarketMind server quotes and scanner plus Orchestrator read-only data.'],
  '/orchestrator':['Where trade ideas are checked by the rules and you decide. Look at Active trades first, then the approval queue. Nothing is placed for you.','The read-only Orchestrator dashboard embedded from this PC.'],
};

export default function CardGuide({pathname}){
  const [standaloneUrl,setStandaloneUrl]=useState('');
  const [meaning,owner]=PAGE[pathname] || ['Check the source, time and units before interpreting this information.','The service that supplies this page (see System for its status).'];
  useEffect(()=>{if(pathname==='/orchestrator')setStandaloneUrl(orchestratorDashboardUrl(window.location));},[pathname]);
  useEffect(()=>{
    if(pathname==='/orchestrator')return;
    let timer;const original=new WeakMap();
    function collect(){
      // Form labels already name their controls. Mutating them after server render can race a streamed
      // client boundary and produce a hydration warning, so keep card hints on data/readout elements only.
      const nodes=[...document.querySelectorAll('.content-wrap article, .content-wrap section, .content-wrap [class*="card"], .content-wrap [class*="panel"], .content-wrap th, .content-wrap dt')];
      for(const node of nodes){
        if(node.closest('.workspace-modal') || node.querySelector('.metric-help') || node.closest('.metric-help') || node.querySelector('section,article'))continue;
        if(!original.has(node))original.set(node,node.getAttribute('title') || '');
        const label=node.querySelector('h2,h3,[class*="cardLabel"]')?.textContent || node.textContent?.slice(0,120) || '';
        // F6-08: only a term-specific explanation goes into a card tooltip; the generic page text and internal
        // file names stay out of price panels (the page's "?" popover keeps the page-level meaning).
        const title=cardTooltip(label,original.get(node));
        if(!title)continue;
        if(node.title!==title)node.title=title;
        node.setAttribute('aria-description',title);
      }
    }
    collect();const root=document.querySelector('.content-wrap');
    const observer=new MutationObserver(()=>{clearTimeout(timer);timer=setTimeout(collect,150);});
    observer.observe(root,{childList:true,subtree:true});
    return()=>{observer.disconnect();clearTimeout(timer);};
  },[pathname,meaning,owner]);
  return <div className="page-learning-help"><MetricHelp meaning={meaning} owner={owner} action={pathname==='/orchestrator' && standaloneUrl ? <a href={standaloneUrl} target="_blank" rel="noreferrer">Open Orchestrator standalone</a> : null}/></div>;
}
