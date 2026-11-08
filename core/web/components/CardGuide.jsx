'use client';
// The page explanation (what this page means for you, where it comes from) and the card tooltips. Lead decision 24 Oct
// (t595 empty band): the floating "?" over the page and the 56 px it reserved under every page are gone. 29 Oct: the
// explanation is "About this page" in the header's ? menu on every page (PageAbout, drawn in the shell's dialog); it sat
// in the alerts rail's foot, which T-2116 closes on every load, so it was out of reach until the rail was opened.
import { useEffect } from 'react';
import {cardTooltip} from '../lib/card-guide';

const PAGE = {
  "/dashboard":["How is the market moving, and what is the plan? The strip shows the opening gap, market trend, stocks and sectors up, next event and news on your trades. Start with Ideas on the Desk, then NIFTY plan, NIFTY 50 today, Bank NIFTY today and Events. Sectors, Biggest moves and Heatmap follow. The phase card is Morning brief, Yesterday’s result or Evening recap; closed days use the last session.", "Market prices and events from market-data, with the plan and idea counts from the ideas service."],
  "/orchestrator":["Which verified idea do you take, and how big? The strip shows Ready - verified, Being tested on paper, Alerts today, Favoured side and Room today. Choose an idea in Ready - verified, Being tested on paper or Done today. Read Decision and Size first, then Trade levels, Against the plan and Past results. Option strike context, This idea’s alerts and the labelled AI note add context. You choose the size and place any order yourself.", "The ideas service reads the rules and their evidence. Broker and market-data reads supply account and quote facts."],
  "/personal-trades":["What is your money doing? Today’s strip shows Net today, Open P&L, Won / lost, Profit given back and Rules broken. The list runs Needs you, Open, Carried and Closed today. Read Alerts on your trades and the Selected trade; its drawer holds charges and fills. History has its own period totals, Trades, Results by idea type, Journal and evening notes, and Import tradebook.", "Read-only broker fills and the trades service’s stored trade records; prices come from market-data."],
  "/portfolio":["What needs a look in your holdings? The strip shows Holdings value, Today, Total P&L and Needs a look. Cards run Needs a look, Keep an eye on, News on what you hold and Concentration. A research reading is not an executed trade.", "Read-only holdings and prices from broker and market-data, with recorded news."],
  "/market-insight":["Where are option positions building? The strip shows Nearest strike, Most put positions at, Most call positions at, Puts vs calls near price and Expected move by expiry. Read Positions by strike, Change in positions today and Near-price signals, then What this means, Easy to trade?, Find a contract and Past ideas. Rules and reference are in Help. These are recorded readings, not a forecast.", "Market-data supplies the option snapshots; the ideas service supplies saved ideas and contract settings."],
  "/chart":["What does this chart show, with your levels? The strip shows Price now for contracts, To your stop, To Target 1, Chart high-low and Volume today. Read Trade levels, Chart high-low and Past ideas on this symbol; Open in Trades takes you to the trade record. The toolbar groups Lines, Indicators and Options lines. The latest closed candle’s time is in the chart corner.", "Recorded candles and live quotes from market-data, with read-only trade levels and saved ideas."],
  "/news":["Which reported stories touch you? The strip shows Your trades and holdings, Today’s ideas, Market-wide, Newest and Feed. Cards follow that order, then Other stocks. Open a stock or story for its full text, publication time and original source. Reported explanations are context, not proven causes or trading instructions.", "The broker service records configured news feeds; account, watchlist and idea reads match stories to your stocks."],
  "/system":["What needs fixing before you use the app? Health’s strip shows Ready to trade, Kite, Services, Tonight’s jobs and Backups. Read Needs fixing first, then Trading readiness, each service, Data collection, slow pages, Automation, Daily reliability, Safety and AI. Jobs holds tonight’s chain and every job; Storage the stores, backups and disks; Kite and accounts the login and API use; Settings every setting and the live switches.", "Read-only service, job and host health records. A connected service can still have missing or stale data."],
  "/backtesting":["How did an idea type perform on recorded days? Idea types shows Make money, Lose money, Passed all tests, Trades tested and Results as of. Read Needs a look, Idea types ranked and Closest to passing; the drawer holds results by market trend. Historical results depend on costs, fills, period and sample size.", "Recorded backtest calculations and their evidence; a passing test is not proof of future returns."],
  "/paper-ledger":["What is on paper now, and what happened to recorded paper ideas? Paper trades today lists each one with its open or closed result after costs. Compare their recorded outcomes and evidence. Paper results are separate from your real trades and never place an order.", "The ideas service’s stored paper records and their recorded market prices."],
  "/development":["What work is recorded for MarketMind? Review requirements, ownership and review status on the local project board. A passing test is not financial validation.", "The project board and development summary kept on this machine, read-only."],
};

const FALLBACK=['Check the source, time and units before interpreting this information.','The service that supplies this page (see System for its status).'];
const pageText=(pathname)=>PAGE[pathname] || FALLBACK;

/** The page's explanation: what it means for you and where it comes from (the shell's "About this page" dialog). */
export function PageAbout({pathname}){
  const [meaning,owner]=pageText(pathname);
  return <><strong>What it means for you</strong><p>{meaning}</p><strong>Where it comes from</strong><p>{owner}</p></>;
}

/** Owner 5 Nov 03:08 (a list card's tooltip ended in the generic "stop" glossary entry): a node inside an area whose
 * elements carry their own tooltips (data-own-tooltip), a dialog or a node holding whole sections gets no glossary. */
export function wantsGuide(node){
  return !(node.closest('.workspace-modal,[data-own-tooltip]') || node.querySelector('section,article'));
}

/** The card tooltips of the page (term-specific explanations on cards, table heads and terms); draws nothing itself. */
export default function CardGuide({pathname}){
  useEffect(()=>{
    if(pathname==='/orchestrator')return;
    let timer;const original=new WeakMap();
    function collect(){
      // Form labels already name their controls. Mutating them after server render can race a streamed
      // client boundary and produce a hydration warning, so keep card hints on data/readout elements only.
      const nodes=[...document.querySelectorAll('.content-wrap article, .content-wrap section, .content-wrap [class*="card"], .content-wrap [class*="panel"], .content-wrap th, .content-wrap dt')];
      for(const node of nodes){
        if(!wantsGuide(node))continue;
        if(!original.has(node))original.set(node,node.getAttribute('title') || '');
        const label=node.querySelector('h2,h3,[class*="cardLabel"]')?.textContent || node.textContent?.slice(0,120) || '';
        // F6-08: only a term-specific explanation goes into a card tooltip; the generic page text and internal
        // file names stay out of price panels (the rail's "About this page" keeps the page-level meaning).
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
  },[pathname]);
  return null;
}
