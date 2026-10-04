'use client';
import { Children, cloneElement, isValidElement, useState, useEffect, useRef } from 'react';

function heading(node){
  if(!isValidElement(node))return '';
  if(['h2','h3'].includes(node.type)||String(node.props.className || '').includes('panel-title'))return Children.toArray(node.props.children).filter(v=>typeof v==='string').join(' ').trim();
  for(const child of Children.toArray(node.props.children)){const found=heading(child);if(found)return found;}
  return '';
}

export default function SectionDeck({children}){
  const [active,setActive]=useState(0);
  const previous=useRef(null);
  let nodes=Children.toArray(children),wrapper=null;
  if(nodes.length===1&&isValidElement(nodes[0])&&nodes[0].type==='div'){
    wrapper=nodes[0];nodes=Children.toArray(wrapper.props.children);
  }
  const sections=nodes.filter(node=>isValidElement(node)&&node.type==='section');
  const labels=sections.map((node,i)=>heading(node)||node.props['aria-label']||`View ${i+1}`);
  const signature=labels.join('|');
  useEffect(()=>{
    if(previous.current){const added=labels.findIndex(label=>!previous.current.includes(label));if(added>=0)setActive(added);}
    previous.current=labels;
  },[signature]);
  if(sections.length<2)return <>{children}</>;
  const chosen=Math.min(active,sections.length-1);
  const content=<div className="section-deck"><nav className="compact-view-tabs" aria-label="Page sections">{sections.map((node,i)=><button key={node.key || i} aria-pressed={i===chosen} onClick={()=>setActive(i)}>{heading(node)||node.props['aria-label']||`View ${i+1}`}</button>)}</nav><div className="section-deck-panel">{nodes.map(node=>{const i=sections.indexOf(node);return i<0?node:cloneElement(node,{hidden:i!==chosen,style:{...node.props.style,display:i!==chosen?'none':node.props.style?.display}});})}</div></div>;
  return wrapper?cloneElement(wrapper,{className:'section-deck-wrapper',style:{...wrapper.props.style,height:'100%',minHeight:0}},content):content;
}
