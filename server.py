"""Ops Monitor · run with python3 server.py"""
import argparse
import base64
import hmac
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from config import APP_VERSION, DEFAULT, require, validate
from history import History
from monitor import Resources, probe

STATIC = Path(__file__).resolve().parent / "static"
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/styles.css": ("styles.css", "text/css")}


class Dashboard(ThreadingHTTPServer):
    allow_reuse_address = True
    request_queue_size = 32

    def __init__(self, bind, config, data, password):
        require(bind[0] == "127.0.0.1" or len(password) >= 12,
                "对外监听须设置至少 12 位的 OPS_PASSWORD，并配合 HTTPS 反代使用")
        self.auth = b"Basic " + base64.b64encode(("admin:" + password).encode()) if password else None
        self.history = History(data / "monitor.sqlite3")
        self.cfg = config
        self.snapshot = {"rows": [], "ts": 0, "resources": {}}
        self.stop = threading.Event()
        self.started = time.time()
        super().__init__(bind, Handler)
        self.self_url = f"http://127.0.0.1:{self.server_port}/api/health"
        for c in config["checks"]:
            if c["target"] == "self":
                c["target"] = self.self_url
        self.display = {k: v for k, v in config.items() if k != "checks"}

    def collect(self):
        resources = Resources()
        resources.sample()
        checks = self.cfg["checks"]
        with ThreadPoolExecutor(max_workers=12) as pool:
            while not self.stop.is_set():
                start = time.monotonic()
                results = list(pool.map(lambda c: probe(c, self.cfg), checks))
                now = int(time.time())
                rows = self.history.record(checks, results, self.cfg["failures"], now)
                self.snapshot = dict(rows=rows, ts=now, resources=resources.sample())
                self.stop.wait(max(1, self.cfg["interval"] - (time.monotonic() - start)))

    def current(self):
        snap = self.snapshot
        stale = time.time() - (snap["ts"] or self.started) > self.cfg["interval"] * 2 + self.cfg["timeout"]
        return dict(snap, stale=stale, alerts=self.history.alerts(), version=APP_VERSION,
                    settings=self.display)


class Handler(BaseHTTPRequestHandler):
    server_version = "OpsMonitor"
    sys_version = ""
    timeout = 10

    def log_message(self, *args):
        pass  # Do not log request paths or headers.

    def send(self, code, body=b"", mime="text/plain"):
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False).encode()
            mime = "application/json"
        self.send_response(code)
        if code == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="Ops Monitor", charset="UTF-8"')
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        if self.server.auth:
            return hmac.compare_digest(self.server.auth, self.headers.get("Authorization", "").encode())
        return re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d+)?", self.headers.get("Host", "")) is not None

    def do_GET(self):
        path = self.path.partition("?")[0]
        if path == "/api/health":
            return self.send(200, dict(ok=True, version=APP_VERSION))
        if not self.authorized():
            return self.send(401 if self.server.auth else 403)
        if path == "/api/status":
            return self.send(200, self.server.current())
        if path in ASSETS:
            file, mime = ASSETS[path]
            body = (STATIC / file).read_bytes().replace(b"__APP_VERSION__", APP_VERSION.encode())
            return self.send(200, body, mime)
        self.send(404)

    def do_POST(self):
        if not self.authorized():
            return self.send(401 if self.server.auth else 403)
        if self.headers.get("X-Ops-Action") != "ack":
            return self.send(403)
        match = re.fullmatch(r"/api/alerts/([0-9]{1,15})/read", self.path)
        if not match:
            return self.send(404)
        self.server.history.acknowledge(int(match[1]))
        self.send(200, dict(ok=True))


def load(path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as file:
            json.dump(DEFAULT, file, ensure_ascii=False, indent=2)
    return validate(json.loads(path.read_text(encoding="utf-8")))


def main():
    parser = argparse.ArgumentParser(description="Ops Monitor")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--config", type=Path)
    parser.add_argument("--port", type=int, default=8890)
    parser.add_argument("--bind", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1")
    parser.add_argument("--check", action="store_true", help="仅校验已有配置")
    args = parser.parse_args()
    os.umask(0o077)
    path = args.config or args.data / "config.json"
    try:
        if args.check or args.config:
            require(path.is_file(), "指定的配置不存在")
        config = load(path)
        if args.check:
            print(f"配置有效，共 {len(config['checks'])} 项检测")
            return
        args.data.mkdir(parents=True, exist_ok=True)
        with Dashboard((args.bind, args.port), config, args.data, os.getenv("OPS_PASSWORD", "")) as srv:
            print(f"Ops Monitor {APP_VERSION} · http://{args.bind}:{srv.server_port} · {path}", flush=True)
            threading.Thread(target=srv.collect, daemon=True).start()
            try:
                srv.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                srv.stop.set()
    except (ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
