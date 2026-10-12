const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);

const project = (value, keys) => {
  if (!isRecord(value)) return {};
  return Object.fromEntries(keys.filter(key => value[key] !== undefined).map(key => [key, value[key]]));
};

const ACCOUNT_FIELDS = ['id', 'name', 'bankName', 'currency', 'currentBalance', 'createdAt'];

export function financeAccountDto(value) {
  return project(value, ACCOUNT_FIELDS);
}

export function financeAccountsResponseDto(value) {
  if (!isRecord(value) || !Array.isArray(value.items)) return { items: [], total: 0 };
  const total = Number.isFinite(value.total) ? value.total : value.items.length;
  return { items: value.items.map(financeAccountDto), total };
}

export function financeAccountCreateRequestDto(value) {
  return project(value, ['name', 'bankName', 'currency', 'openingBalance']);
}

export function financeAccountsErrorDto(value) {
  if (!isRecord(value)) return {};
  return project(value, ['detail', 'message']);
}
