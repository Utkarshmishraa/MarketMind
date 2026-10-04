'use client';
import Link from 'next/link';
import Icon from './Icon';
import styles from './ui.module.css';

// The label is both the accessible name and the hover/focus tooltip, so icon-only controls stay discoverable.
/** @param {{icon: string, label: string, onClick?: () => void, href?: string, disabled?: boolean, busy?: boolean, pressed?: boolean, tone?: string, type?: 'button'|'submit', tipAlign?: 'left'}} props */
export default function IconButton({icon, label, onClick, href, disabled, busy, pressed, tone, type = 'button', tipAlign}) {
  const className = [styles.iconButton, tone && styles[tone], busy && styles.busy].filter(Boolean).join(' ');
  const content = <><Icon name={icon} size={16} /><span className={styles.tip} data-align={tipAlign}>{label}</span></>;
  if (href && /^https?:/.test(href)) return <a className={className} href={href} aria-label={label} target="_blank" rel="noopener noreferrer">{content}</a>;
  if (href) return <Link className={className} href={href} aria-label={label}>{content}</Link>;
  return (
    <button type={type} className={className} aria-label={label} onClick={onClick}
      disabled={disabled || busy} aria-busy={busy || undefined} aria-pressed={pressed}>
      {content}
    </button>
  );
}
