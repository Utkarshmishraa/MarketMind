import { NextResponse } from 'next/server';
import { brokerRequestDto, kiteCredentialsDto } from './broker-dto';
import { brokerService } from './broker-service.server';
import { trustedWriter } from '@/lib/host-guard.mjs';

// The two Kite steps the browser cannot send straight to the server proxy: saving the key/secret (the reply is filtered
// to non-secret fields here) and the login redirect (built on the server, checked here before the browser follows it).
// Every other broker call goes through lib/backend-transport.js backendUrl() to /api/broker (T-1207).
const response = (data: unknown, status = 200, headers?: HeadersInit) => NextResponse.json(data, { status, headers });

// T-3313: a second Kite account is named by its registry id (core/config/kite_limits.yaml accounts); anything else is
// dropped, so the primary account's requests are exactly as before.
export function kiteAccountParam(value: unknown): string {
  const id = String(value || '').trim();
  return /^[a-z][a-z0-9_]{0,15}$/.test(id) && id !== 'primary' ? id : '';
}

function backToSettings(code: string): Response {
  return new Response(null, { status: 303, headers: { Location: `/system?${new URLSearchParams({ kite_error: code })}`, 'Cache-Control': 'no-store' } });
}

export const brokerController = {
  async saveKiteCredentials(request: Request) {
    // Committee review 13 Nov 2026 (security P1): only the owner saves the Kite key/secret, checked here too (middleware.js
    // refuses it first); the broker acts only on the owner's mark that brokerService adds after this check
    if (!trustedWriter(request.headers)) return response({ detail: 'View only from this device' }, 403, { 'Cache-Control': 'no-store' });
    try {
      const body = brokerRequestDto(await request.json(), ['api_key', 'api_secret', 'account']);
      if (Object.hasOwn(body, 'account') && !kiteAccountParam(body.account)) delete body.account;
      const result = await brokerService.saveKiteCredentials(body);
      // T-490: The server's plain refusal on a non-live machine is shown as is (it carries no credential).
      if (result.status === 403 && typeof (result.data as {detail?: unknown})?.detail === 'string') return response({ detail: (result.data as {detail: string}).detail }, 403);
      if (!result.ok) return response({ detail: 'Kite credentials could not be saved. Check both values and try again.' }, result.status);
      return response(kiteCredentialsDto(result.data), result.status, { 'Cache-Control': 'no-store' });
    } catch {
      return response({ detail: 'Kite credentials could not be saved because the MarketMind server is unavailable.' }, 503);
    }
  },
  async kiteLogin(request?: Request | null) {
    try {
      const account = kiteAccountParam(request ? new URL(request.url).searchParams.get('account') : '');
      const result = await brokerService.getKiteLogin(account);
      const prefix = 'https://kite.zerodha.com/connect/login?';
      if (result.status >= 300 && result.status < 400 && result.location.startsWith(prefix)) {
        const redirected = NextResponse.redirect(result.location, 302);
        redirected.headers.set('Cache-Control', 'no-store');
        redirected.headers.set('Referrer-Policy', 'no-referrer');
        return redirected;
      }
      return backToSettings(result.status === 409 ? 'no_saved_key' : result.status === 403 ? 'not_live_machine' : 'unavailable');
    } catch {
      return backToSettings('unavailable');
    }
  },
};
