"""Local control port for button boxes (Elgato Stream Deck plugin, or anything that can send HTTP).

    GET  http://127.0.0.1:8737/state      -> JSON: frequency, band, their call, speeds, ON AIR, theme colours
    POST http://127.0.0.1:8737/action     {"do": "send"} / {"do": "macro", "kind": "cq"} / {"do": "tune", "hz": 100}

Safety: listens on 127.0.0.1 only (nothing on the network can reach it), and every request must carry
the header  X-ZBM2: 1 . Web pages can't add that header to a request without our permission (we never
grant it), so a website open in your browser can't press SEND for you."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8737
HEADER = 'X-ZBM2'

# what a button may ask for -> the app method name that does it (run on the GUI thread)
ACTIONS = {'send', 'stop', 'log', 'new', 'macro', 'tune', 'band', 'listen', 'open_freq', 'match',
           'wpm', 'volume', 'focus'}
MACROS = {'cq', 'answer', 'report', '73', 'agn', 'qrs', 'call'}


class ControlServer:
    def __init__(self, get_state, do_action, port=PORT):
        self.get_state, self.do_action = get_state, do_action
        self.port = PORT if port is None else int(port)
        self.httpd = None
        self.err = ''

    def start(self):
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(b)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(b)

            def _ok(self):
                if self.headers.get(HEADER) != '1' or self.headers.get('Origin'):
                    self._reply(403, {'error': 'missing X-ZBM2 header (or sent from a web page)'})
                    return False
                return True

            def do_OPTIONS(self):                      # CORS preflight: always refused
                self._reply(403, {'error': 'no'})

            def do_GET(self):
                if not self._ok():
                    return
                if self.path.split('?')[0] != '/state':
                    return self._reply(404, {'error': 'unknown path'})
                try:
                    self._reply(200, outer.get_state())
                except Exception as e:
                    self._reply(500, {'error': str(e)})

            def do_POST(self):
                if not self._ok():
                    return
                if self.path.split('?')[0] != '/action':
                    return self._reply(404, {'error': 'unknown path'})
                try:
                    n = min(int(self.headers.get('Content-Length') or 0), 4096)
                    req = json.loads(self.rfile.read(n) or b'{}')
                except (ValueError, OSError):
                    return self._reply(400, {'error': 'bad JSON'})
                what = str(req.get('do', ''))
                if what not in ACTIONS:
                    return self._reply(400, {'error': f'unknown action {what!r}', 'actions': sorted(ACTIONS)})
                if what == 'macro' and str(req.get('kind')) not in MACROS:
                    return self._reply(400, {'error': 'unknown macro', 'macros': sorted(MACROS)})
                outer.do_action(req)
                self._reply(200, {'ok': True})

        try:
            self.httpd = ThreadingHTTPServer(('127.0.0.1', self.port), H)
        except OSError as e:
            self.err = f'control port {self.port} busy ({e})'
            return False
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name='control').start()
        return True

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
