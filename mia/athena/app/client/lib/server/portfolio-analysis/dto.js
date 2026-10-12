export function portfolioAnalysisResponseDto(data) {
  // The current public contract is Athena's portfolio-analysis object as returned by the service.
  return data;
}

export function portfolioAnalysisFallbackDto(now = Date.now) {
  return {
    concentrationRisk: 'unknown',
    sectorExposure: [],
    pnlCommentary: 'Live portfolio analysis is temporarily unavailable. Showing fallback state.',
    insights: [],
    holdingInsights: [],
    mutualFunds: [],
    mutualFundInsights: [],
    activeBroker: '',
    activeAccount: '',
    generatedAt: new Date(now()).toISOString(),
  };
}
