// T-394.2 (shell v2): the server's read-only rule for one request, mirrored from lib/web-access.mjs gateRemoteRequest:
// a request marked by the LAN gateway is read-only while MIA_WEB_PHONE_WRITES is not "allow" (config.phoneReadOnly)
// and the gateway did not report https. The strip shows the Read-only pill from this flag only (review must-fix 5).
import {isGatewayRequest} from '../../lib/web-access.mjs';

/** {lan, readOnly} for a request's headers and the web-access config. Pure. */
export function readOnlyFor(headers, config) {
  const lan = isGatewayRequest(headers);
  const https = headers.get('x-forwarded-proto') === 'https';
  return {lan, readOnly: lan && Boolean(config?.phoneReadOnly) && !https};
}
