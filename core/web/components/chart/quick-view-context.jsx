'use client';
// T-1475 / T-1655: the light half of the one Contract quick view (./ContractQuickView.jsx): the shell's provider, the
// hook and <ContractLink> every page uses, and the mount point that downloads the drawer's code only when a quick view
// opens (about 25 KB gzip that every page shipped before). Read-only.
import {Component, createContext, useCallback, useContext, useMemo, useRef, useState} from 'react';
import dynamic from 'next/dynamic';
import {DrawerEntry} from '@/components/ui/Drawer';
import {reportCrash} from '@/lib/page-crash';
import {quickContract} from './quick-contract';
import styles from './ContractQuickView.module.css';

export const QUICK_VIEW_DRAWER_ID = 'quick-view';
const QuickViewContext = createContext({open: () => false, close: () => {}, current: null});
export const useContractQuickView = () => useContext(QuickViewContext);

/** The one quick view of the app. `staleSeconds` / `closed`: the shell's quote stale limit and market phase. */
export function ContractQuickViewProvider({children, staleSeconds = null, closed = false}) {
  const [current, setCurrent] = useState(null);   // {contract, onClosed}
  const ref = useRef(null);
  ref.current = current;
  const open = useCallback((input, {onClosed = null} = {}) => {
    const contract = quickContract(input);
    if (!contract) return false;
    setCurrent({contract, onClosed});
    return true;
  }, []);
  const close = useCallback(() => {
    const was = ref.current;
    setCurrent(null);
    if (was?.onClosed) { try { was.onClosed(); } catch { /* the drawer is closed either way */ } }
  }, []);
  const api = useMemo(() => ({open, close, current, staleSeconds, closed}), [open, close, current, staleSeconds, closed]);
  return <QuickViewContext.Provider value={api}>{children}</QuickViewContext.Provider>;
}

const QuickViewBody = dynamic(() => import('./ContractQuickView').then(m => m.ContractQuickView), {ssr: false});

/**
 * T-3570 (live 16 Nov 14:30: a chart error in the quick view took the whole tab down to "MarketMind stopped working on
 * this tab"): the drawer lives in the shell, above every page's error boundary, so the quick view carries its own. A
 * failure inside it shows a short card with Try again in the drawer; the page, alerts and sound keep running.
 */
export class QuickViewBoundary extends Component {
  constructor(props) { super(props); this.state = {error: null}; }
  static getDerivedStateFromError(error) { return {error}; }
  componentDidCatch(error) { reportCrash(error, 'quick-view'); }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" data-testid="quick-view-crash">
        <p><b>This quick view stopped working</b></p>
        <p className={styles.dim}>The page, alerts and sound keep running. What failed has been noted for checking.</p>
        <button type="button" className="ui-btn" data-testid="quick-view-crash-retry" onClick={() => this.setState({error: null})}>Try again</button>
      </div>
    );
  }
}

/**
 * Where the shell draws the quick view: in the app's one drawer (ui/Drawer, T-1666), nothing (and no download) until
 * one is open. Opened from inside another drawer it stacks (Back returns); from the page it replaces any drawer. A new
 * contract re-opens it (openKey), so a page link while it is stacked starts the stack again.
 */
export function ContractQuickViewDrawer() {
  const {current, close} = useContractQuickView();
  const c = current?.contract || null;
  return (
    <DrawerEntry open={Boolean(c)} id={QUICK_VIEW_DRAWER_ID} openKey={c?.key} onClose={close}
      title={c ? <span data-testid="quick-view-title">{c.label}</span> : null}
      state={c?.exchange ? <span className="ui-chip" data-tone="info">{c.exchange}</span> : null}>
      {c ? <QuickViewBoundary key={c.key}><QuickViewBody contract={c} /></QuickViewBoundary> : null}
    </DrawerEntry>
  );
}

/**
 * A contract or symbol that opens the quick view: a real <button> (Enter / Space open it, focus comes back to it on
 * close). `contract`: anything quickContract reads (a Tracker leg, a chain row's contract, {symbol, exchange}).
 * @param {{contract: object | null | undefined, children?: import('react').ReactNode, className?: string, title?: string,
 *   stopPropagation?: boolean, [attr: string]: unknown}} props
 */
export function ContractLink({contract, children, className = '', title, stopPropagation = false, ...rest}) {
  const {open} = useContractQuickView();
  const parsed = quickContract(contract);
  const usable = Boolean(parsed);
  if (!usable) return <span className={className}>{children}</span>;
  // a caller's own class (a chip) styles the button; otherwise it reads as underlined text in its place
  return <button type="button" className={className ? `${className} ${styles.cursor}` : `${styles.link} ui-plain`} data-quick-view="open"
    aria-label={`Open ${parsed.label} quick view`} title={title || 'Contract quick view: chart, price, levels (Esc closes)'} {...rest}
    onClick={(event) => { if (stopPropagation) event.stopPropagation(); open(contract); }}>{children}</button>;
}
