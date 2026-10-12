import { serverBackend } from '@/lib/server-backends.js';
import { newsResponseDto, newsStaleDto, newsUnavailableDto } from './news-dto.js';

export function createNewsService({ backendUrl = () => serverBackend('athena'), request = (...args) => fetch(...args) } = {}) {
  let lastPayload = null;
  return {
    async get(query = '') {
      try {
        const response = await request(`${backendUrl()}/news${query}`, {
          cache: 'no-store', signal: AbortSignal.timeout(20000),
        });
        const payload = await response.json();
        if (payload && typeof payload === 'object') lastPayload = payload;
        return { status: response.status, body: newsResponseDto(payload) };
      } catch (error) {
        if (lastPayload) return { status: 200, body: newsStaleDto(lastPayload) };
        return { status: 503, body: newsUnavailableDto(error) };
      }
    },
  };
}

export const newsService = createNewsService();
