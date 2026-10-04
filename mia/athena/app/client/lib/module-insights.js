export function mapNewsInsightCard(card) {
  if (!card) return null;
  return {
    id: card.id,
    moduleTag: card.moduleTag || 'news',
    title: card.title || 'News module',
    summary: card.summary || '',
    confidence: Number(card.confidence || 0),
    sourceCount: Number(card.sourceCount || 0),
    timestamp: card.timestamp || '',
    detail: card.detail || {},
  };
}

export function mapFinanceInsightCard(card) {
  if (!card) return null;
  return {
    id: card.id,
    moduleTag: card.moduleTag || 'finance',
    title: card.title || 'Finance module',
    summary: card.summary || '',
    confidence: Number(card.confidence || 0),
    sourceCount: Number(card.sourceCount || 0),
    timestamp: card.timestamp || '',
    detail: card.detail || {},
  };
}

export function mapPortfolioInsightCard(card) {
  if (!card) return null;
  return {
    id: card.id,
    moduleTag: card.moduleTag || 'portfolio',
    title: card.title || 'Holdings module',
    summary: card.summary || '',
    confidence: Number(card.confidence || 0),
    sourceCount: Number(card.sourceCount || 0),
    timestamp: card.timestamp || '',
    detail: card.detail || {},
  };
}
