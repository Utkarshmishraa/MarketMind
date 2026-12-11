import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {HoldingReviewsGroup, isHoldingReview} from '../components/desk/DeskRows.jsx';

describe('holding reviews stay in one quiet group on Ideas', () => {
  it('groups all displayed holding reviews under one collapsed heading', () => {
    const rows = Array.from({length: 13}, (_, i) => ({key: `review:${i}`, kind: 'review', group: 'stock', band: 'info',
      label: `Your holding · Stock ${i + 1}`, status: 'Review'}));
    const html = renderToStaticMarkup(<HoldingReviewsGroup rows={rows} now={0} selected={null} onSelect={() => {}} moods={{}} />);
    expect(html.match(/data-testid="holding-reviews-group"/g)).toHaveLength(1);
    expect(html).toContain('13 holding reviews');
    expect(html.match(/data-testid="desk-row"/g)).toHaveLength(13);
    expect(html).not.toContain('<details open');
    expect(isHoldingReview({kind: 'review', group: 'idea'})).toBe(false);   // a past day's idea review stays in the list
  });
});
