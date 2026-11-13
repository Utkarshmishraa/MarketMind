'use client';
// T-1398 (T-1394 section 3): the one page template below the header: KPI strip (this page's KPIs only), then the
// content (an optional left menu column of var(--side-col), components/ui/SideNav, and the main column: an optional case card
// over the card grid), and the one drawer over the content. Every page ticket (P1-P8) fills these zones; the zones
// themselves are the same on every page. Presentation only.
import {useEffect, useRef, type ReactNode} from 'react';
import {DrawerProvider} from './Drawer';
import KpiStrip, {type Kpi} from './KpiStrip';
import CardGrid, {type GridCard} from './CardGrid';

export interface PageLayoutProps {
  kpis?: Kpi[];
  cards?: GridCard[];
  /** the left menu column (Desk, Trades, day review): components/ui/SideNav, var(--side-col) wide (Part 9) */
  list?: ReactNode;
  /** a fixed block over the grid (the Desk case card) */
  top?: ReactNode;
  /** a page whose main column is not a card grid passes it here instead of `cards` */
  children?: ReactNode;
  /** the page's own <DrawerEntry> drawers (T-1666), drawn in this page's box like the cards' drawers */
  drawers?: ReactNode;
  label: string;
  /** T-2491: the cards fill their rows (CardGrid fill): for a page that often has only a few cards */
  fill?: boolean;
}

export default function PageLayout({kpis, cards, list, top, children, drawers, label, fill = false}: PageLayoutProps) {
  const hasList = Boolean(list);
  const pageRef = useRef<HTMLDivElement>(null);
  // T-3401 (owner 12 Nov 2026), was T-2419: with a list column, the list scrolls on its own and the main column (the
  // selected case and its cards) stays fixed in view beside it (ui.css .ui-side-scroll and .ui-main). Both are at most
  // the page scroller's own visible height, measured here because the shell's header rows differ per page and per
  // width (never a typed pixel value).
  useEffect(() => {
    const page = pageRef.current;
    const scroller = page?.closest('#shell-content') as HTMLElement | null;
    if (!page || !scroller || typeof ResizeObserver === 'undefined') return undefined;
    const set = () => page.style.setProperty('--ui-scroller-h', `${scroller.clientHeight}px`);
    set();
    const ro = new ResizeObserver(set);
    ro.observe(scroller);
    return () => ro.disconnect();
  }, []);
  return (
    <div className="ui-page" ref={pageRef} data-ui-page={label} data-kpis={kpis && kpis.length ? 'yes' : 'none'}>
      <DrawerProvider>
        {kpis && kpis.length ? <KpiStrip kpis={kpis} label={`${label}: key figures`} /> : null}
        <div className="ui-content" data-list={hasList ? 'side' : undefined}>
          {hasList ? <div className="ui-list ui-side-scroll" role="region" aria-label={`${label}: list`}>{list}</div> : null}
          <div className="ui-main">
            {top || null}
            {cards ? <CardGrid cards={cards} hasList={hasList} label={`${label}: cards`} fill={fill} /> : children}
          </div>
        </div>
        {drawers || null}
      </DrawerProvider>
    </div>
  );
}

export {PageLayout};
