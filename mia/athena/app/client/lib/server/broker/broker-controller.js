import { NextResponse } from 'next/server';
import { LAN_REFUSAL, lanRouteRefusal } from '@/lib/web-access.mjs';
import {
  brokerAccountDto, brokerRequestDto, brokerResponseDto, kiteCredentialsDto,
  kiteDiagnosticsDto, kiteStatusDto,
} from './broker-dto.js';
import { brokerService } from './broker-service.server.js';

const response = (data, status = 200, headers) => NextResponse.json(data, { status, headers });
const accountRefusal = (request) => lanRouteRefusal(request, LAN_REFUSAL.ACCOUNTS);
const kiteRefusal = (request) => lanRouteRefusal(request, LAN_REFUSAL.KITE);
const asJson = async (request) => request.json();
const statusFallback = () => ({ connected: false, hasApiKey: false, hasAccessToken: false, apiKeyHint: '' });
const activeFallback = () => ({ id: null, nickname: 'No account connected', broker: 'zerodha', mcpServer: 'kite-mcp-server', active: false });

function backToSettings(code) {
  return new Response(null, { status: 303, headers: { Location: `/settings?${new URLSearchParams({ kite_error: code })}`, 'Cache-Control': 'no-store' } });
}

export const brokerController = {
  async listAccounts() {
    try {
      const result = await brokerService.listAccounts();
      return response(brokerAccountDto(result.data));
    } catch {
      return response([], 200);
    }
  },
  async createAccount(request) {
    const refusal = accountRefusal(request);
    if (refusal) return refusal;
    const body = brokerRequestDto(await asJson(request), ['nickname', 'broker', 'mcpServer']);
    const result = await brokerService.createAccount(body);
    return response(brokerAccountDto(result.data), result.status);
  },
  async activateAccount(request, context) {
    const refusal = accountRefusal(request);
    if (refusal) return refusal;
    const { id } = await context.params;
    const result = await brokerService.activateAccount(id);
    return response(brokerAccountDto(result.data), result.status);
  },
  async updateAccount(request, context) {
    const refusal = accountRefusal(request);
    if (refusal) return refusal;
    const { id } = await context.params;
    const body = brokerRequestDto(await asJson(request), ['nickname', 'mcpServer']);
    const result = await brokerService.updateAccount(id, body);
    return response(brokerAccountDto(result.data), result.status);
  },
  async removeAccount(request, context) {
    const refusal = accountRefusal(request);
    if (refusal) return refusal;
    const { id } = await context.params;
    const result = await brokerService.removeAccount(id);
    return response(brokerResponseDto(result.data), result.status);
  },
  async getActive() {
    try {
      const result = await brokerService.getActive();
      return response(brokerAccountDto(result.data));
    } catch {
      return response(activeFallback());
    }
  },
  async getKiteStatus() {
    try {
      const result = await brokerService.getKiteStatus();
      return response(kiteStatusDto(result.data), result.status);
    } catch {
      return response(statusFallback(), 503);
    }
  },
  async saveKiteCredentials(request) {
    const refusal = kiteRefusal(request);
    if (refusal) return refusal;
    try {
      const body = brokerRequestDto(await asJson(request), ['api_key', 'api_secret']);
      const result = await brokerService.saveKiteCredentials(body);
      if (!result.ok) return response({ detail: 'Kite credentials could not be saved. Check both values and try again.' }, result.status);
      return response(kiteCredentialsDto(result.data), result.status, { 'Cache-Control': 'no-store' });
    } catch {
      return response({ detail: 'Kite credentials could not be saved because Athena is unavailable.' }, 503);
    }
  },
  async kiteLogin(request) {
    const refusal = kiteRefusal(request);
    if (refusal) return refusal;
    try {
      const result = await brokerService.getKiteLogin();
      const prefix = 'https://kite.zerodha.com/connect/login?';
      if (result.status >= 300 && result.status < 400 && result.location.startsWith(prefix)) {
        const redirected = NextResponse.redirect(result.location, 302);
        redirected.headers.set('Cache-Control', 'no-store');
        redirected.headers.set('Referrer-Policy', 'no-referrer');
        return redirected;
      }
      return backToSettings(result.status === 409 ? 'no_saved_key' : 'unavailable');
    } catch {
      return backToSettings('unavailable');
    }
  },
  async connectKite(request) {
    const refusal = kiteRefusal(request);
    if (refusal) return refusal;
    try {
      const body = brokerRequestDto(await asJson(request), ['api_key', 'api_secret', 'request_token']);
      const result = await brokerService.connectKite(body);
      return response(brokerResponseDto(result.data), result.status);
    } catch {
      return response({ error: 'Token exchange failed' }, 503);
    }
  },
  async completeKite(request) {
    const refusal = kiteRefusal(request);
    if (refusal) return refusal;
    try {
      const body = brokerRequestDto(await asJson(request), ['request_token']);
      const result = await brokerService.completeKite(body);
      return response(brokerResponseDto(result.data), result.ok ? 200 : result.status);
    } catch {
      return response({ detail: 'Kite authentication could not be completed.' }, 502);
    }
  },
  async disconnectKite(request) {
    const refusal = kiteRefusal(request);
    if (refusal) return refusal;
    try {
      const result = await brokerService.disconnectKite();
      return response(brokerResponseDto(result.data), result.status);
    } catch {
      return response({ error: 'Disconnect failed' }, 503);
    }
  },
  async getKiteDiagnostics(request) {
    const refusal = kiteRefusal(request);
    if (refusal) return refusal;
    try {
      const result = await brokerService.getKiteDiagnostics();
      return response(kiteDiagnosticsDto(result.data), result.status);
    } catch {
      return response({ connected: false, checks: [], message: 'Diagnostics unavailable' }, 503);
    }
  },
};
