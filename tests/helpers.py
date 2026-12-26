"""Shared test helpers: a local HTTP server with programmable routes, and paths to the skill's scripts."""
from __future__ import annotations

import contextlib
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "scraping-playbook"
SCRIPTS = SKILL / "scripts"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(SCRIPTS))


class Server:
    """routes: {path: handler(request) -> (status, headers, body)} or a fixed tuple. Unknown paths give 404.
    request has .method .path .query .headers .body .json; every request is logged with its time."""

    def __init__(self, routes=None):
        self.routes = dict(routes or {})
        self.log = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _serve(self):
                parts = urlsplit(self.path)
                length = int(self.headers.get("content-length") or 0)
                body = self.rfile.read(length) if length else b""
                req = type("Req", (), {})()
                req.method, req.path, req.query = self.command, parts.path, parse_qs(parts.query)
                req.headers, req.body = dict(self.headers.items()), body
                req.json = json.loads(body) if body and body[:1] in b"{[" else None
                outer.log.append((time.monotonic(), self.command, self.path))
                route = outer.routes.get(parts.path)
                if route is None:
                    status, headers, out = 404, {"content-type": "text/plain"}, b"not found"
                else:
                    status, headers, out = route(req) if callable(route) else route
                if isinstance(out, str):
                    out = out.encode("utf-8")
                self.send_response(status)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = _serve

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()

    def hits(self, path_prefix):
        return [t for t, _, p in self.log if p.startswith(path_prefix)]


def html(body, status=200, ctype="text/html; charset=utf-8"):
    return status, {"content-type": ctype}, body


def read_jsonl(path):
    return [json.loads(ln) for ln in Path(path).read_text(encoding="utf-8").splitlines() if ln.strip()]


@contextlib.contextmanager
def captured_stdout():
    import io
    old, buf = sys.stdout, io.StringIO()
    sys.stdout = buf
    try:
        yield buf
    finally:
        sys.stdout = old
