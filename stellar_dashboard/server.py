"""Local web server for the dashboard (127.0.0.1 only)."""
from __future__ import annotations

import json
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

from . import __version__
from .addons import AddonContext
from .app import App, build_page, builtin_addons, make_parser
from .game import GameReader
from .paths import home_dir
from .update import UpdateCheck


def make_handler(reader: GameReader, token: str, port: int, addons=(), updates=None):
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
    app = App(reader, addons, updates)

    class Handler(BaseHTTPRequestHandler):
        def _guard(self, api: bool) -> bool:
            # Only requests addressed to this machine (blocks DNS rebinding), and API calls
            # only with this session's token (blocks other web pages from reading data).
            if self.headers.get("Host", "") not in allowed:
                self.send_error(403)
                return False
            origin = self.headers.get("Origin")
            if origin and origin not in {f"http://{h}" for h in allowed}:
                self.send_error(403)
                return False
            if api:
                given = self.headers.get("X-SD-Token", "")
                if not given and "?" in self.path:
                    given = dict(parse_qsl(self.path.split("?", 1)[1])).get("token", "")
                if not secrets.compare_digest(given, token):
                    self.send_error(403)
                    return False
            return True

        def _send(self, body: bytes, ctype: str, code: int = 200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                             "script-src 'self' 'unsafe-inline'; connect-src 'self'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path, _, qs = self.path.partition("?")
            if not self._guard(path.startswith("/api/")):
                return
            if path in ("/", "/index.html"):
                self._send(build_page(token, addons).encode(), "text/html; charset=utf-8")
            elif path.startswith("/api/"):
                body, ctype, code = app.get(path, dict(parse_qsl(qs)))
                self._send(body, ctype, code)
            else:
                self.send_error(404)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if not self._guard(True):
                return
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(min(n, 65536)) or b"{}")
            except json.JSONDecodeError:
                body = {}
            out, ctype, code = app.post(path, body if isinstance(body, dict) else {})
            self._send(out, ctype, code)

        def log_message(self, *a):
            pass

    return Handler


def main(argv=None, addons=()):
    """Start the dashboard. ``addons`` are extra add-ons, loaded after the built-in ones."""
    addons = builtin_addons() + list(addons)
    ap = make_parser(addons)
    args = ap.parse_args(argv)

    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), None)
    except OSError:
        # Already running (for example, started twice): just show the page.
        url = f"http://127.0.0.1:{args.port}/"
        print(f"The dashboard is already running at {url}")
        webbrowser.open(url)
        return
    home = Path(args.data) if args.data else home_dir()
    reader = GameReader(interval=args.poll, market_enabled=not args.no_market,
                        data_dir=home / "dashboard", args=args)
    ctx = AddonContext(args, reader, home)
    for a in addons:
        a.start(ctx)
    reader.start()
    updates = UpdateCheck(__version__, enabled=not args.no_update_check)
    token = secrets.token_urlsafe(24)
    server.RequestHandlerClass = make_handler(reader, token, args.port, addons, updates)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"SO Mini Dashboard {__version__}: {url}")
    print("Read-only: it never buys, sells, queues, claims or sends game input.")
    print("Keep this window open while you use the dashboard. Close it to stop.")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        reader.stop.set()
        server.server_close()
