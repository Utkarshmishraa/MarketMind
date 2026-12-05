// core UI primitives (T-1212, owner 22 Oct 2026: "reusable component design ... dumb components which get data and
// display"). Every page builds from these, so each page has the same layout and look.
//
// Component rules
// 1. Dumb: a primitive imports nothing from lib/ or a domain folder, fetches nothing and decides nothing. States
//    (LIVE, STALE, UNAVAILABLE ...) arrive from the server through a hook in hooks/use<Domain>.ts; StatusChip only
//    shows the state it is given. Numbers arrive formatted.
// 2. Data comes from hooks: pages call hooks/use<Domain>.ts (React Query, one key per endpoint), never fetch() or a
//    poll of their own, and pass slices down as props.
// 3. Slots over flags: past ~8 props a primitive takes ReactNode slots (state, actions, footer, sparkline, empty).
// 4. Styling only from ui.module.css, which uses only app/globals.css tokens (docs/designs/design-system/tokens.json).
//    No inline colours, no page-level copies of a card, chip or table.
// 5. Meaning never by colour alone: every state has a word and a shape; up/down has an arrow or sign.
// 6. Layout (R-108, T-3663): every page's cards go in the one CardGrid (via PageLayout), packed by layout.json grid.
// 7. Every read shows one of loading (Loading), failed (ErrorState), nothing yet (EmptyState) or the data.
// 8. Every primitive has a vitest covering each state (tests/ui-primitives.test.tsx).

export {default as Section} from './Section';
export type {SectionProps} from './Section';
export {default as Card} from './Card';
export type {CardProps} from './Card';
export {default as StatTile} from './StatTile';
export type {StatTileProps} from './StatTile';
export {default as StatusChip, CHIP_STATES} from './StatusChip';
export type {StatusChipProps, ChipState} from './StatusChip';
export {default as DataTable} from './DataTable';
export type {Column, ColumnGroup, DataTableProps, SortState} from './DataTable';
export {EmptyState} from './EmptyState';
export type {EmptyStateProps} from './EmptyState';
export {default as ErrorState} from './ErrorState';
export type {ErrorStateProps} from './ErrorState';
export {default as ReadError} from './ReadError';
export type {ReadErrorProps} from './ReadError';
export {default as Loading} from './Loading';
export type {LoadingProps} from './Loading';
export {default as Sparkline} from './Sparkline';
export type {SparklineProps} from './Sparkline';

// Existing primitives (unchanged).
export {default as KeyValueRows} from './KeyValueRows';
export {default as FactRows} from './FactRows';
export {default as FactTiles} from './FactTiles';
export {default as DetailPanel} from './DetailPanel';
export type {DetailRow, DetailTable} from './DetailPanel';
export type {FactTile} from './FactTiles';
export type {FactRow} from './FactRows';
export {default as PageHeader, Details, PageAbout} from './PageHeader';
export {default as IconButton} from './IconButton';
export {default as Icon} from './Icon';
export {default as AiLabel, aiLabelText, NOT_ADVICE, AI_OFF} from './AiLabel';
export {default as AfterMount} from './AfterMount';
export {default as WarningTooltip} from './WarningTooltip';

// T-1398 (T-1394 one layout): the page template and its zones on the shared core (lib/ui-core, styles lib/ui-core/ui.css)
export {default as PageLayout} from './PageLayout';
export type {PageLayoutProps} from './PageLayout';
export {default as KpiStrip, KpiCard, kpiView} from './KpiStrip';
export type {Kpi, KpiRule} from './KpiStrip';
export {default as CardGrid, useGridCols} from './CardGrid';
export type {GridCard} from './CardGrid';
export {DrawerEntry, DrawerProvider, useDrawer} from './Drawer';
export type {DrawerContent, DrawerEntryProps} from './Drawer';
export {default as PageBar} from './PageBar';
export type {PageTab} from './PageBar';
export {UnavailableState, StaleState, EmptyLine, AgeChip, Chip} from './StateLine';
// T-4056: the one Updating mark while a new choice is read (the last answer stays on screen: lib/held-choice.ts)
export {UPDATING_WORD, UpdatingChip, markUpdating, markHeld} from './Updating';
// T-1445: the clock for ages is the minute clock (an age can change at most once a minute); useAgeNow is the same hook
export {useAgeNow, useNow} from './use-now';
export {default as Popover, useDismiss, placePanel, holdsTypedText} from './Popover';
// UI refinement (owner 16 Nov 2026: one look on every page): the provenance chip and the "Being built" placeholder
export {default as ProvenanceChip} from './ProvenanceChip';
export {default as BeingBuilt, BEING_BUILT} from './BeingBuilt';
export {default as ChoiceChips} from './ChoiceChips';
export {default as DayInput, dayInWords} from './DayInput';
export type {Choice} from './ChoiceChips';
