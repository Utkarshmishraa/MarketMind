type Obj = Record<string, unknown>;
export function kiteCredentialsDto(value: unknown): {saved: boolean; hasApiKey: boolean; apiKeyHint: string} {
  const source: Obj = value && typeof value === 'object' ? (value as Obj) : {};
  return {
    saved: source.saved === true,
    hasApiKey: source.hasApiKey === true,
    apiKeyHint: typeof source.apiKeyHint === 'string' ? source.apiKeyHint : '',
  };
}

export function brokerRequestDto(value: unknown, fields: readonly string[]): Obj {
  const source: Obj = value && typeof value === 'object' ? (value as Obj) : {};
  return Object.fromEntries(fields.filter((key) => Object.hasOwn(source, key)).map((key) => [key, source[key]]));
}
