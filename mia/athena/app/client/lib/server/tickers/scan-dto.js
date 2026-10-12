export function tickerScanRunRequestDto(body) {
  const { forceUniverseRefresh = false, maxSymbols = 0 } = body;
  return { forceUniverseRefresh, maxSymbols };
}

export function tickerScanOfflineDto(error) {
  return {
    running: false,
    lastRunAt: null,
    lastDurationMs: 0,
    lastError: error instanceof Error ? error.message : 'backend-offline',
    activeTickers: 0,
    totalAlerts: 0,
    lastRun: null,
    intervalSeconds: 60,
    offline: true,
  };
}

export function tickerScanTimeoutDto() {
  return {
    accepted: false,
    running: true,
    message: 'Scan trigger timed out waiting for backend confirmation. Scanner may still be starting; watch scan status.',
    symbolsScanned: 0,
    alertsCreated: 0,
    durationMs: 0,
    source: 'manual_trigger_timeout',
    detail: 'backend timeout',
  };
}

export function tickerScanUnavailableDto(error) {
  return {
    message: 'Ticker scan proxy could not reach the AI service.',
    detail: error instanceof Error ? error.message : 'unknown error',
  };
}

export function tickerScanNonJsonDto(raw) {
  return { message: 'Ticker scan proxy received a non-JSON backend response.', raw };
}
