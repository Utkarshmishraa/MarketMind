'use client';
// The page explanation (what this page means for you, where it comes from) and the card tooltips. Lead decision 24 Oct
// (t595 empty band): the floating "?" over the page and the 56 px it reserved under every page are gone. 29 Oct: the
// explanation is "About this page" in the header's ? menu on every page (PageAbout, drawn in the shell's dialog); it sat
// in the alerts rail's foot, which T-2116 closes on every load, so it was out of reach until the rail was opened.
import { useEffect } from 'react';
import {cardTooltip} from '../lib/card-guide';
import {usePageHelp} from './ui/use-page-help';

const PAGE = {
  // T-3268 (owner 8 Nov): one short line each, the page's question and where its data comes from
  "/home":["Market move and today’s plan: gap, trend, breadth, sectors, next event, news on your trades.", "Market prices and events from market data; plan and idea counts from the ideas service."],
  "/ideas":["What needs you now: ready ideas, alerts, open positions and risk at the stop. You place any order.", "One prepared read from the ideas service and the Trade Tracker; prices from Kite."],
  "/trades":["Your money today: net, open P&L, won / lost, given back, rules broken; the last 30 days.", "Read-only broker fills and stored trades; prices from market data."],
  "/trades?tab=day":["Every idea the system raised that day, alerted or not, and what happened to it: which worked, which failed.", "Stored ideas, alerts and paper outcomes from the ideas service on recorded prices; paper and simulated, not your account."],
  "/trades?tab=holdings":["Your holdings: value, today, total P&L, what needs a look, news and concentration.", "Read-only holdings and prices from broker and market data, with recorded news."],
  "/option-chain":["Where option positions build: strikes, change today, near-price signals. Readings, not a forecast.", "Option snapshots from market data; saved ideas and contract settings from the ideas service."],
  "/charts":["The chart with your levels: price, to stop, to Target 1, range, volume, options lines.", "Candles and quotes from market data, with read-only trade levels and saved ideas."],
  "/news":["Stories that touch you: your trades and holdings, today’s ideas, market-wide. Context, not causes.", "News feeds recorded by the broker service, matched to your stocks."],
  "/system":["What to fix before you trade: health, jobs, storage, Kite and accounts, settings.", "Read-only service, job and host records; a connected service can still lack data."],
  "/research":["What wins now, your setups, idea types and rules after costs; Test reruns a day or a setup.", "Recorded backtest results; a pass is not proof of future returns."],
  "/research?tab=paper":["Paper trades now and past paper ideas, after costs. Separate from your trades; no orders.", "Stored paper records and their recorded prices, from the ideas service."],
  "/development":["Recorded MarketMind work: requirements, owners and review status.", "The project board on this machine, read-only."],
};

/** The page's cards in reading order (a list of names, shown as one line). */
const CARDS = {
  "/home":['The chosen index: its day chart','Biggest moves','Sectors','Heatmap','Trade ideas','NIFTY plan','Every index (a day line each)','Events','Morning brief / Yesterday’s result / Evening recap'],
  "/ideas":['Act now','Watch','Info','NIFTY and BANK NIFTY','Each row: price now (last close off-market), one status word, the reason'],
  "/trades":['Your trades','Open','Last 30 days','Result by idea type','Evening notes','Check against Kite','Pullback read','Trade file'],
  "/trades?tab=day":['Every idea (the table)','Your trades this day','By kind','By rule'],
  "/trades?tab=holdings":['Needs a look','Keep an eye on','News on what you hold','Concentration'],
  "/option-chain":['Positions by strike','Change in positions today','Near-price signals','What this means','Easy to trade?','Find a contract','Past ideas','Straddle premium · nearest strike (strip)','Help'],
  "/charts":['Trade levels','Chart high-low','Past ideas on this symbol','Open in Trades','Toolbar: Lines, Indicators, Options lines'],
  "/news":['Your trades and holdings','Today’s ideas','Market-wide','Other stocks'],
  "/system":['Needs fixing','Trading readiness','Services','Data collection','Slow pages','Automation','Daily reliability','Safety','AI','Jobs','Storage','Kite and accounts','Settings'],
  "/research":['Results: Winning now','My strategies','Idea types','The day against your trades','Research rules','Test: Run a recorded day','Recorded days','Options alert lane','Your setup','Run it','Past runs','Compare two runs','Named setups','Details'],
  "/research?tab=paper":['Paper trades today','Recorded outcomes'],
  "/development":['Requirements','Ownership','Review status'],
};

const FALLBACK=['Check the source, time and units first.','The service behind this page (its status is on System).'];
const pageText=(pathname)=>PAGE[pathname] || FALLBACK;

/** The page's explanation: what it means for you, its cards, the card guide (owner 10 Nov 2026: each card's and
 *  control's one short line, which no longer sits behind a "?" of its own; lib/ui-core/page-help.ts) and where it comes from
 *  (the shell's "About this page"). */
export function PageAbout({pathname}){
  const [meaning,owner]=pageText(pathname);
  const cards=CARDS[pathname];
  const guide=usePageHelp();
  return <><strong>What it means for you</strong><p>{meaning}</p>{cards?<><strong>Cards</strong><p>{cards.join(' · ')}</p></>:null}
    {guide.length?<><strong>Card guide</strong><ul data-testid="page-card-guide">{guide.map(({title,help})=><li key={`${title}|${help}`}><b>{title}</b>: {help}</li>)}</ul></>:null}
    <strong>Where it comes from</strong><p>{owner}</p></>;
}

/** Owner 5 Nov 03:08 (a list card's tooltip ended in the generic "stop" glossary entry): a node inside an area whose
 * elements carry their own tooltips (data-own-tooltip), a dialog or a node holding whole sections gets no glossary. */
export function wantsGuide(node){
  return !(node.closest('.workspace-modal,[data-own-tooltip]') || node.querySelector('section,article'));
}

/** The card tooltips of the page (term-specific explanations on cards, table heads and terms); draws nothing itself. */
export default function CardGuide({pathname}){
  useEffect(()=>{
    if(pathname==='/ideas')return;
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
