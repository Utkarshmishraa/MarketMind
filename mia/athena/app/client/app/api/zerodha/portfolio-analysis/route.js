import { portfolioAnalysisController } from '@/lib/server/portfolio-analysis/controller.js';

export async function GET(request) {
  return portfolioAnalysisController.get(request);
}
