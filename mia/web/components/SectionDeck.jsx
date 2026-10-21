'use client';
import { Children, cloneElement, isValidElement, useState, useEffect, useRef } from 'react';

function heading(node){
  if(!isValidElement(node))return '';
  if(['h2','h3'].includes(node.type)||String(node.props.className || '').includes('panel-title'))return Children.toArray(node.props.children).filter(v=>typeof v==='string').join(' ').trim();
  for(const child of Children.toArray(node.props.children)){const found=heading(child);if(found)return found;}
  return '';
}

// 6 Oct (layered header): the tab bar is header layer 3 (class `section-tabs`, one sticky line). `initial` (optional)
// names the tab to open first (exact label or its start); that tab is also listed first. Without it nothing changes.
// `aside` (optional) sits at the end of the tab line (e.g. the page's About disclosure), so it costs no extra row.
export default function SectionDeck({children,initial,aside}){
  const [active,setActive]=useState(null);
  const previous=useRef(null);
  let nodes=Children.toArray(children),wrapper=null;
  if(nodes.length===1&&isValidElement(nodes[0])&&nodes[0].type==='div'){
    wrapper=nodes[0];nodes=Children.toArray(wrapper.props.children);
  }
  const sections=nodes.filter(node=>isValidElement(node)&&node.type==='section');
  const labels=sections.map((node,i)=>heading(node)||node.props['aria-label']||`View ${i+1}`);
  const signature=labels.join('|');
  useEffect(()=>{
    if(previous.current&&!initial){const added=labels.findIndex(label=>!previous.current.includes(label));if(added>=0)setActive(added);}
    previous.current=labels;
  },[signature]);
  if(sections.length<2)return <>{aside}{children}</>;
  const wanted=initial?labels.findIndex(label=>label===initial||label.startsWith(initial)):-1;
  const chosen=Math.min(active===null?Math.max(wanted,0):active,sections.length-1);
  const order=wanted>0?[wanted,...sections.map((_,i)=>i).filter(i=>i!==wanted)]:sections.map((_,i)=>i);
  const content=<div className="section-deck"><div className="section-tabs-row"><nav className="compact-view-tabs section-tabs" aria-label="Page sections">{order.map(i=>{const node=sections[i];return <button key={node.key || i} aria-pressed={i===chosen} onClick={()=>setActive(i)}>{labels[i]}</button>;})}</nav>{aside?<span className="section-tabs-aside">{aside}</span>:null}</div><div className="section-deck-panel">{nodes.map(node=>{const i=sections.indexOf(node);return i<0?node:cloneElement(node,{hidden:i!==chosen,style:{...node.props.style,display:i!==chosen?'none':node.props.style?.display}});})}</div></div>;
  return wrapper?cloneElement(wrapper,{className:'section-deck-wrapper',style:{...wrapper.props.style,height:'100%',minHeight:0}},content):content;
}
