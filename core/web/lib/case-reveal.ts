// T-2419 (owner 30 Oct): how far the page scroller moves so a selected row's case head is in view - 0 when it already
// is (beside the list the case column is sticky, so selecting a card never moves the list the trader is reading).
type Span = {top: number; bottom: number};

export function caseRevealDelta(view: Span | null | undefined, box: Pick<Span, 'top'> | null | undefined): number {
  if (!view || !box) return 0;
  return box.top >= view.top && box.top < view.bottom ? 0 : box.top - view.top;
}
