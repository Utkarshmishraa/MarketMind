export function tickerUniverseRequestDto(input) {
  return { forceRefresh: input?.forceRefresh !== false };
}

export function tickerUniverseResponseDto(data) {
  return data;
}

export function tickerUniverseOfflineDto() {
  return { items: [], total: 0, offset: 0, limit: 0, offline: true };
}

export function tickerUniverseSyncErrorDto(error) {
  return {
    message: 'Ticker universe sync proxy could not reach the AI service.',
    detail: error instanceof Error ? error.message : 'unknown error',
  };
}
