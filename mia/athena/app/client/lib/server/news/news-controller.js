import { NextResponse } from 'next/server';
import { newsService } from './news-service.server.js';

export function createNewsController(service = newsService) {
  return {
    async get(request) {
      const result = await service.get(new URL(request.url).search || '');
      return NextResponse.json(result.body, { status: result.status });
    },
  };
}

export const newsController = createNewsController();
