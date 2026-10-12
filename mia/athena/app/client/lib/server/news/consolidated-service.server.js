import { serverBackend } from '@/lib/server-backends.js';
import { consolidatedNewsResponseDto, consolidatedNewsUnavailableDto } from './consolidated-dto.js';

export function createConsolidatedNewsService({ backendUrl = () => serverBackend('athena'), request = (...args) => fetch(...args) } = {}) {
  return {
    async get(query = '') {
      try {
        const response = await request(`${backendUrl()}/news/consolidated${query}`, {
          cache: 'no-store', signal: AbortSignal.timeout(15000),
        });
        const body = await response.json();
        return { status: response.status, body: consolidatedNewsResponseDto(body) };
      } catch {
        return { status: 200, body: consolidatedNewsUnavailableDto() };
      }
    },
  };
}

export const consolidatedNewsService = createConsolidatedNewsService();
