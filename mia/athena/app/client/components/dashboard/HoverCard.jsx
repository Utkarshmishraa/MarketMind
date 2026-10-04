'use client';
import {useCallback, useState} from 'react';
import styles from './Dashboard.module.css';

const WIDTH = 260;

// One floating card per panel instead of a tooltip per element; follows hover and keyboard focus.
export function useHoverCard() {
  const [card, setCard] = useState(null);
  const show = useCallback((event, content) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const right = rect.right + 8 + WIDTH < window.innerWidth;
    const left = right ? rect.right + 8 : Math.max(8, rect.left - WIDTH - 8);
    const top = Math.min(Math.max(8, rect.top), window.innerHeight - 200);
    setCard({content, left, top});
  }, []);
  const hide = useCallback(() => setCard(null), []);
  const bind = useCallback(content => ({
    onMouseEnter: event => show(event, content),
    onMouseLeave: hide,
    onFocus: event => show(event, content),
    onBlur: hide,
  }), [show, hide]);
  const node = card ? (
    <div className={styles.hoverCard} role="tooltip" style={{left: card.left, top: card.top, width: WIDTH}}>{card.content}</div>
  ) : null;
  return {bind, node, hide};
}

export function HoverRows({rows}) {
  return (
    <dl className={styles.hoverRows}>
      {rows.filter(Boolean).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>
  );
}
