const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);

const project = (value, keys) => {
  if (!isRecord(value)) return {};
  return Object.fromEntries(keys.filter(key => value[key] !== undefined).map(key => [key, value[key]]));
};

const TRANSACTION_FIELDS = ['id', 'accountId', 'type', 'category', 'amount', 'note', 'postedAt'];

export function financeTransactionDto(value) {
  return project(value, TRANSACTION_FIELDS);
}

export function financeTransactionsResponseDto(value) {
  if (!isRecord(value) || !Array.isArray(value.items)) return { items: [], total: 0 };
  const total = Number.isFinite(value.total) ? value.total : value.items.length;
  return { items: value.items.map(financeTransactionDto), total };
}

export function financeTransactionCreateRequestDto(value) {
  return project(value, ['accountId', 'type', 'category', 'amount', 'note', 'postedAt']);
}

export function financeTransactionsErrorDto(value) {
  if (!isRecord(value)) return {};
  return project(value, ['detail', 'message']);
}
