import { describe, expect, it } from 'vitest';

import {
  mapFinanceInsightCard,
  mapNewsInsightCard,
  mapPortfolioInsightCard,
} from '../lib/module-insights.js';

describe('module insight mappers', () => {
  it('maps news insight cards', () => {
    const card = mapNewsInsightCard({
      id: 'n-1',
      moduleTag: 'news',
      title: 'News',
      summary: 'Summary',
      confidence: 0.72,
      sourceCount: 4,
      timestamp: '2026-07-01T00:00:00+00:00',
      detail: { ticker: 'NIFTY50' },
    });

    expect(card.moduleTag).toBe('news');
    expect(card.detail.ticker).toBe('NIFTY50');
  });

  it('maps finance insight cards', () => {
    const card = mapFinanceInsightCard({
      id: 'f-1',
      moduleTag: 'finance',
      title: 'Finance',
      summary: 'Summary',
      confidence: 0.9,
      sourceCount: 1,
      timestamp: '2026-07-01T00:00:00+00:00',
      detail: { accountId: 'acc-1' },
    });

    expect(card.moduleTag).toBe('finance');
    expect(card.detail.accountId).toBe('acc-1');
  });

  it('maps portfolio insight cards', () => {
    const card = mapPortfolioInsightCard({
      id: 'p-1',
      moduleTag: 'portfolio',
      title: 'Portfolio',
      summary: 'Summary',
      confidence: 0.81,
      sourceCount: 1,
      timestamp: '2026-07-01T00:00:00+00:00',
      detail: { accountBroker: 'zerodha' },
    });

    expect(card.moduleTag).toBe('portfolio');
    expect(card.detail.accountBroker).toBe('zerodha');
  });
});
