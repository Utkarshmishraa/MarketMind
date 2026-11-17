import {describe, it, expect} from 'vitest';
import {mapFeed} from '../components/ai/news/model';

// T-3837: when the company names stories are matched with are not current, the feed's status line says so (the AI
// service's plain sentence); a current list adds nothing.
const fetchedAt = '2026-11-17T05:45:00+00:00';
const now = Date.parse('2026-11-17T05:50:00+00:00');

describe('news company names note', () => {
  it('adds the note to the feed status line', () => {
    const note = 'Company names for matching stories are 23 h old: the rebuild failed at the last news run and is tried again at the next one.';
    const feed = mapFeed([{items: [], fetchedAt, ingestion: {sourceCount: 3, namesNote: note}} as never], {}, now);
    expect(feed.status.endsWith(` · ${note}`)).toBe(true);
  });

  it('adds nothing when the list is current or the page is older', () => {
    for (const ingestion of [{sourceCount: 3, namesNote: null}, {sourceCount: 3}]) {
      const feed = mapFeed([{items: [], fetchedAt, ingestion} as never], {}, now);
      expect(feed.status).not.toContain('Company names');
    }
  });
});
