const SENSITIVE_FIELD = /^(?:api_?key|api_?secret|access_?token|request_?token|password|passwd|secret|credentials?)$/i;

function safeValue(value) {
  if (Array.isArray(value)) return value.map(safeValue);
  if (!value || typeof value !== 'object') return value;
  return Object.fromEntries(Object.entries(value)
    .filter(([key]) => !SENSITIVE_FIELD.test(key))
    .map(([key, child]) => [key, safeValue(child)]));
}

export function brokerAccountDto(value) {
  if (Array.isArray(value)) return value.map(brokerAccountDto);
  if (!value || typeof value !== 'object') return value;
  if (!Object.hasOwn(value, 'id')) return safeValue(value);
  const allowed = ['id', 'nickname', 'broker', 'mcpServer', 'active', 'addedAt', 'config_invalid'];
  return Object.fromEntries(allowed.filter((key) => Object.hasOwn(value, key)).map((key) => [key, safeValue(value[key])]));
}

export function brokerResponseDto(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  const allowed = [
    'connected', 'already_connected', 'user_id', 'user_name', 'apiKeyHint', 'message', 'warning',
    'detail', 'error', 'disconnected', 'removed',
  ];
  return Object.fromEntries(allowed
    .filter((key) => Object.hasOwn(value, key))
    .map((key) => [key, safeValue(value[key])]));
}

export function kiteStatusDto(value) {
  const source = value && typeof value === 'object' ? value : {};
  return {
    connected: source.connected === true,
    hasCredentials: source.hasCredentials === true,
    hasApiKey: source.hasApiKey === true,
    hasApiSecret: source.hasApiSecret === true,
    hasAccessToken: source.hasAccessToken === true,
    tokenExpired: source.tokenExpired === true,
    tokenUnverified: source.tokenUnverified === true,
    tokenValid: source.tokenValid === true,
    apiKeyHint: typeof source.apiKeyHint === 'string' ? source.apiKeyHint : '',
    // T-839: the login time behind the top bar's "Kite since HH:MM" chip (Athena sends it only while the token is
    // valid). Dropping it here left the chip blank live while the tests, which mocked this route, passed.
    connectedSince: typeof source.connectedSince === 'string' && Number.isFinite(Date.parse(source.connectedSince))
      ? source.connectedSince : null,
  };
}

export function kiteCredentialsDto(value) {
  const source = value && typeof value === 'object' ? value : {};
  return {
    saved: source.saved === true,
    hasApiKey: source.hasApiKey === true,
    apiKeyHint: typeof source.apiKeyHint === 'string' ? source.apiKeyHint : '',
  };
}

export function kiteDiagnosticsDto(value) {
  const source = value && typeof value === 'object' ? value : {};
  const checks = Array.isArray(source.checks) ? source.checks.map((row) => ({
    name: typeof row?.name === 'string' ? row.name : '',
    ok: row?.ok === true,
    httpStatus: Number.isFinite(row?.httpStatus) ? row.httpStatus : null,
    errorType: typeof row?.errorType === 'string' ? row.errorType : '',
    message: typeof row?.message === 'string' ? row.message : '',
  })) : [];
  return {
    connected: source.connected === true,
    checks,
    permissionIssueDetected: source.permissionIssueDetected === true,
    scopePermissionIssueDetected: source.scopePermissionIssueDetected === true,
    tokenIssueDetected: source.tokenIssueDetected === true,
    message: typeof source.message === 'string' ? source.message : 'Diagnostics unavailable',
  };
}

export function brokerRequestDto(value, fields) {
  const source = value && typeof value === 'object' ? value : {};
  return Object.fromEntries(fields.filter((key) => Object.hasOwn(source, key)).map((key) => [key, source[key]]));
}
