import { serverBackendUrl } from '@/lib/server-backends.js';
import { stockDeepDiveResponseDto, stockDeepDiveUnavailableDto } from './deep-dive-dto.js';

export function createStockDeepDiveService({ backendUrl = serverBackendUrl, request = (...args) => fetch(...args) } = {}) {
  return {
    async get(ticker, query = '') {
      try {
        const encoded = encodeURIComponent(String(ticker ?? ''));
        const url = backendUrl('athena', `/stocks/${encoded}/deep-dive${query}`);
        const response = await request(url, { cache: 'no-store' });
        const body = await response.json();
        return { status: response.status, body: stockDeepDiveResponseDto(body) };
      } catch {
        return { status: 502, body: stockDeepDiveUnavailableDto() };
      }
    },
  };
}

export const stockDeepDiveService = createStockDeepDiveService();
