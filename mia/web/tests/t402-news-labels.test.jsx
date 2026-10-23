import { describe, expect, it } from 'vitest';
import {
  feedResponseText,
  indiaImpactLabel,
  newsAttribution,
  newsOutlet,
  reportedOutletsText,
} from '../lib/market-display';

describe('news labels preserve the limits of the evidence', () => {
  it('labels keyword channels as possible, not proven causes', () => {
    expect(indiaImpactLabel({ channel: 'Rates / currency / capital flows' }))
      .toBe('MarketMind keyword rule · possible channel: Rates / currency / capital flows · not proven cause.');
  });

  it('shows the publisher and the feed that carried it', () => {
    expect(newsAttribution({ source: 'Google News RSS | The Economic Times' }))
      .toBe('The Economic Times · via Google News RSS');
  });

  it('reports successful feeds against the configured active feed count', () => {
    expect(feedResponseText({ sourceCount: 4, activeSources: 7, sourcesCompleted: 7 })).toBe('4 of 7 feeds responded');
  });

  it('describes outlet counts without claiming verification', () => {
    expect(reportedOutletsText({ verification: { sourceCount: 3 } }))
      .toBe('Reported by 3 outlets (not fact verification)');
  });

  it('gives the outlet alone for the story row (T-1485: no "via Google India Feed 123" on the row)', () => {
    expect(newsOutlet({ source: 'Google India Feed 123 | BusinessLine' })).toBe('BusinessLine');
    expect(newsOutlet({})).toBe('Publisher unavailable');
  });
});
