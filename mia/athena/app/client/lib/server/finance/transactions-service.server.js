import { serverBackend } from '@/lib/server-backends.js';
import {
  financeTransactionCreateRequestDto,
  financeTransactionDto,
  financeTransactionsErrorDto,
  financeTransactionsResponseDto,
} from './transactions-dto.js';

const offlineGet = () => ({ transactions: [], offline: true });
const offlinePost = () => ({ message: 'AI service offline' });

export function createFinanceTransactionsService({
  backendUrl = () => serverBackend('athena'),
  request = fetch,
  timeout = seconds => AbortSignal.timeout(seconds),
} = {}) {
  async function send(path, options, fallback, successDto) {
    try {
      const response = await request(`${backendUrl()}${path}`, {
        cache: 'no-store', signal: timeout(10000), ...options,
      });
      const payload = await response.json();
      const body = response.ok ? successDto(payload) : financeTransactionsErrorDto(payload);
      return { status: response.status, body };
    } catch {
      return { status: fallback.status, body: fallback.body };
    }
  }

  return {
    get(accountId) {
      const suffix = accountId ? `?account_id=${encodeURIComponent(accountId)}` : '';
      return send(`/finance/transactions${suffix}`, {}, { status: 200, body: offlineGet() }, financeTransactionsResponseDto);
    },
    post(payload) {
      return send('/finance/transactions', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(financeTransactionCreateRequestDto(payload)),
      }, { status: 503, body: offlinePost() }, financeTransactionDto);
    },
  };
}

export const financeTransactionsService = createFinanceTransactionsService();
