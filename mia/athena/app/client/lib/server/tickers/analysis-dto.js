export function tickerAnalysisUnavailableDto(error) {
  return {
    message: 'Ticker analysis proxy could not reach the AI service.',
    detail: error instanceof Error ? error.message : 'unknown error',
  };
}

export function tickerAnalysisNonJsonDto(raw) {
  return {
    message: 'Ticker analysis proxy received a non-JSON backend response.',
    detail: String(raw || '').slice(0, 240),
  };
}

export function tickerAnalysisResultDto(body) {
  // The endpoint's established response is the Athena analysis object itself.
  return body;
}
