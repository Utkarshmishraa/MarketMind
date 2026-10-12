import http from 'http';
import { serverBackendRequestOptions } from '@/lib/server-backends.js';
import { tickerAnalysisNonJsonDto, tickerAnalysisUnavailableDto, tickerAnalysisResultDto } from './analysis-dto.js';

function backendGet(path, timeoutMs = 45000) {
  return new Promise((resolve, reject) => {
    const req = http.request(serverBackendRequestOptions('athena', path, 'GET'), (res) => {
      const parts = [];
      res.on('data', (chunk) => parts.push(chunk));
      res.on('end', () => {
        const raw = Buffer.concat(parts).toString('utf-8');
        if (!raw) {
          resolve({ status: res.statusCode || 502, body: {} });
          return;
        }
        try {
          resolve({ status: res.statusCode || 502, body: JSON.parse(raw) });
        } catch {
          resolve({ status: res.statusCode || 502, body: tickerAnalysisNonJsonDto(raw) });
        }
      });
      res.on('error', reject);
    });
    req.setTimeout(timeoutMs, () => {
      req.destroy();
      reject(new Error('backend timeout'));
    });
    req.on('error', reject);
    req.end();
  });
}

export function createTickerAnalysisService({ requestBackend = backendGet } = {}) {
  return {
    async get(symbol, query = '') {
      const encoded = encodeURIComponent(String(symbol || '').trim());
      const path = `/tickers/${encoded}/analysis${query || ''}`;
      try {
        const result = await requestBackend(path, 45000);
        return { status: result.status, body: tickerAnalysisResultDto(result.body) };
      } catch (error) {
        return { status: 503, body: tickerAnalysisUnavailableDto(error) };
      }
    },
  };
}

export const tickerAnalysisService = createTickerAnalysisService();
