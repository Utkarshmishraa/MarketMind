import { serverBackend } from '@/lib/server-backends.js';
import { financeForecastOfflineDto, financeForecastResponseDto } from './forecast-dto.js';

export function createFinanceForecastService({
  backendUrl = () => serverBackend('athena'),
  request = (...args) => fetch(...args),
} = {}) {
  return {
    async get() {
      try {
        const response = await request(`${backendUrl()}/finance/forecast`, {
          cache: 'no-store',
          signal: AbortSignal.timeout(10_000),
        });
        const payload = await response.json();
        return { status: response.status, body: financeForecastResponseDto(payload) };
      } catch {
        return { status: 200, body: financeForecastOfflineDto() };
      }
    },
  };
}

export const financeForecastService = createFinanceForecastService();
