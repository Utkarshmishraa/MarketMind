export function kiteCredentialsDto(value) {
  const source = value && typeof value === 'object' ? value : {};
  return {
    saved: source.saved === true,
    hasApiKey: source.hasApiKey === true,
    apiKeyHint: typeof source.apiKeyHint === 'string' ? source.apiKeyHint : '',
  };
}

export function brokerRequestDto(value, fields) {
  const source = value && typeof value === 'object' ? value : {};
  return Object.fromEntries(fields.filter((key) => Object.hasOwn(source, key)).map((key) => [key, source[key]]));
}
