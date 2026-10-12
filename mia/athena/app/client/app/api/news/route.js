import { newsController } from '@/lib/server/news/news-controller.js';

export async function GET(request) {
  return newsController.get(request);
}
