import gzip
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("APITESTER_NO_WEBENGINE", "1")  # Chromium is not started in headless tests


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("APITESTER_DATA_DIR", str(tmp_path))
    from app.core import database

    instance = database.Database(tmp_path / "test.db")
    instance.migrate()
    database.set_db(instance)
    yield instance
    database.set_db(None)
    instance.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _echo(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        payload = {"method": self.command, "path": self.path, "headers": dict(self.headers.items()),
                   "body": body.decode("latin-1")}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Set-Cookie", "session=abc; Path=/; HttpOnly")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/slow"):
            time.sleep(1.5)
        if self.path.startswith("/stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            try:
                for _ in range(50):
                    self.wfile.write(b"x" * 1024)
                    self.wfile.flush()
                    time.sleep(0.05)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the client cancelled
            return
        if self.path.startswith("/page"):
            data = (b"<!doctype html><html><head><title>Demo</title><style>body{font-family:sans-serif;"
                    b"margin:32px;color:#212121}h1{color:#ff6c37}.card{border:1px solid #ddd;border-radius:8px;"
                    b"padding:16px;max-width:420px}</style></head><body><h1>Hello from the server</h1>"
                    b"<div class='card'><p>This HTML response is rendered in <b>Preview</b> mode.</p>"
                    b"<ul><li>JavaScript is disabled</li><li>Links do not navigate</li></ul></div></body></html>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path.startswith("/gzip"):
            data = gzip.compress(b'{"zipped": true}')
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path.startswith("/missing"):
            self.send_response(404)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "9")
            self.end_headers()
            self.wfile.write(b"not found")
            return
        self._echo()

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _echo


@pytest.fixture(scope="module")
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture
def live_server(tmp_path):
    """The real sync server running with uvicorn on a free port."""
    import socket

    import uvicorn

    sys.path.insert(0, str(ROOT / "server"))
    from apitester_server.main import create_app

    app = create_app(str(tmp_path / "live-server.db"))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)
