import { serverBackend } from '@/lib/server-backends.js';
import {
  financeAccountCreateRequestDto,
  financeAccountDto,
  financeAccountsErrorDto,
  financeAccountsResponseDto,
} from './accounts-dto.js';

const offlineGet = () => ({ accounts: [], offline: true });
const offlinePost = () => ({ message: 'AI service offline' });

export function createFinanceAccountsService({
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
      const body = response.ok ? successDto(payload) : financeAccountsErrorDto(payload);
      return { status: response.status, body };
    } catch {
      return { status: fallback.status, body: fallback.body };
    }
  }

  return {
    get: () => send('/finance/accounts', {}, { status: 200, body: offlineGet() }, financeAccountsResponseDto),
    post: payload => send('/finance/accounts', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(financeAccountCreateRequestDto(payload)),
    }, { status: 503, body: offlinePost() }, financeAccountDto),
  };
}

export const financeAccountsService = createFinanceAccountsService();
