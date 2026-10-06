"""M-001 reproduction: one event containing NaN wedges market_observability.client.TelemetryClient for good.
Runs the REAL TelemetryClient from a `git archive c2a4309` copy (path via argv[1] = .../mia), against a throwaway loopback HTTP
sink on a random port (no service is touched). Expected (defect): events emitted AFTER the NaN event are never delivered."""
import http.server, json, sys, threading, time, os
sys.path.insert(0, sys.argv[1])
got = []
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers['content-length'])); got.append(json.loads(body)['event'])
        self.send_response(200); self.end_headers(); self.wfile.write(b'{}')
    def log_message(self, *a): pass
srv = http.server.HTTPServer(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ['MARKET_TELEMETRY_URL'] = f'http://127.0.0.1:{srv.server_port}/x'
from market_observability.client import TelemetryClient
c = TelemetryClient('TRACKER')
c.emit('before_nan'); time.sleep(0.5)
c.emit('poison', atr=float('nan'))
for i in range(5): c.emit(f'after_{i}')
time.sleep(7)
print('delivered:', got); print('queue depth still:', c.queue.qsize())
c.emit('later'); time.sleep(3); print('delivered after 10 s:', got)
sys.stdout.flush(); os._exit(0)
