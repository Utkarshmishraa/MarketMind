import { serverBackend } from '@/lib/server-backends.js';
import {
  allocationRecommendationDto,
  salaryCreditErrorDto,
  salaryCreditRequestDto,
} from './salary-credit-dto.js';

export function createFinanceSalaryCreditService({
  backendUrl = () => serverBackend('athena'),
  request = fetch,
  timeout = seconds => AbortSignal.timeout(seconds),
} = {}) {
  return {
    async post(payload) {
      try {
        const response = await request(`${backendUrl()}/finance/salary-credit`, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify(salaryCreditRequestDto(payload)),
          cache: 'no-store',
          signal: timeout(10000),
        });
        const body = await response.json();
        return {
          status: response.status,
          body: response.ok ? allocationRecommendationDto(body) : salaryCreditErrorDto(body),
        };
      } catch {
        return { status: 502, body: { message: 'AI service unavailable' } };
      }
    },
  };
}

export const financeSalaryCreditService = createFinanceSalaryCreditService();
