import base64
import http.client
import json
import os
import secrets
import ssl
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from config import APP_VERSION, DEFAULT, validate
from history import History
from monitor import probe
from server import Dashboard, load


def device(**service):
    return {"devices": [{"name": "node", "services": [dict(name="check", **service)]}]}


def check(**service):
    return validate(device(**service))["checks"][0]


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)

    def test_config(self):
        p = self.path / "data" / "config.json"
        self.assertEqual(load(p), validate(DEFAULT))
        self.assertEqual(load(p), validate(DEFAULT))
        self.assertEqual(len(load(Path("examples/config.json"))["checks"]), 3)

    def test_invalid(self):
        bad = [device(url="self"), device(url="file:///tmp"), device(url="https://u@example.org/"),
               device(url="http://localhost/?query"), device(url="https://example.org/", statuses=[800]),
               device(host="localhost", port=65536), device(host="a", port=80, link="javascript:void(0)"),
               device(directory="relative"), dict(DEFAULT, failures=0), dict(DEFAULT, typo=42),
               dict(DEFAULT, devices=DEFAULT["devices"] * 2)]
        for doc in bad:
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                validate(doc)

    def test_backup(self):
        c = check(directory=str(self.path), pattern="*.bak", max_hours=1)
        self.assertEqual(probe(c, DEFAULT)["count"], 0)
        (self.path / "ignore").touch()
        old = self.path / "old.bak"
        old.touch()
        os.utime(old, (1, 1))
        self.assertEqual(probe(c, DEFAULT)["state"], "down")
        (self.path / "new.bak").touch()
        result = probe(c, DEFAULT)
        self.assertEqual((result["count"], result["state"]), (2, "ok"))
        self.assertNotIn(str(self.path), json.dumps(result))

    def test_history(self):
        p = self.path / "db"
        db = History(p)
        checks = validate(DEFAULT)["checks"]

        def record(state, ts):
            return db.record(checks, [dict(state=state, detail=state)], 2, ts)[0]

        record("down", 1)
        self.assertFalse(db.alerts())
        db = History(p)
        record("down", 2)
        db.acknowledge(db.alerts()[0]["n"])
        record("down", 3)
        self.assertEqual(len(db.alerts()), 1)
        self.assertTrue(db.alerts()[0]["seen"])
        self.assertIsNone(db.alerts()[0]["recovered"])
        self.assertEqual(record("ok", 4)["uptime"], 25)
        self.assertEqual(db.alerts()[0]["recovered"], 4)
        record("warn", 5)
        record("warn", 6)
        self.assertEqual(len(db.alerts()), 2)
        self.assertFalse(db.alerts()[0]["seen"])
        self.assertEqual(record("ok", 90000)["samples"], 1)
        self.assertTrue(db.alerts()[0]["seen"])
        record("ok", 32 * 86400)
        self.assertEqual(db.alerts(), [])

    def test_tls(self):
        c = check(host="localhost", port=443, tls=True)
        with patch("monitor.socket.create_connection"), patch("monitor.TLS.wrap_socket") as wrap:
            sock = wrap.return_value.__enter__.return_value
            sock.version.return_value = "TLS"
            sock.getpeercert.return_value = {
                "notAfter": time.strftime("%b %d %H:%M:%S %Y GMT", time.gmtime(time.time() + 3600))}
            self.assertEqual(probe(c, DEFAULT)["state"], "warn")
            wrap.side_effect = ssl.SSLCertVerificationError()
            self.assertEqual(probe(c, DEFAULT)["state"], "down")

    def test_no_open_bind(self):
        with self.assertRaises(ValueError):
            Dashboard(("0.0.0.0", 0), validate(DEFAULT), self.path, "")

    def start(self, password=""):
        srv = Dashboard(("127.0.0.1", 0), validate(DEFAULT), self.path, password)
        self.addCleanup(srv.server_close)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.srv = srv
        return srv

    def request(self, path, method="GET", **headers):
        conn = http.client.HTTPConnection(*self.srv.server_address, timeout=3)
        try:
            conn.request(method, path, headers=headers)
            res = conn.getresponse()
            return res.status, res.read().decode()
        finally:
            conn.close()

    def test_access(self):
        password = secrets.token_urlsafe(24)
        self.start(password)
        self.assertEqual(self.request("/api/status")[0], 401)
        self.assertEqual(self.request("/")[0], 401)
        self.assertEqual(self.request("/api/health")[0], 200)
        auth = base64.b64encode(("admin:" + password).encode()).decode()
        status, payload = self.request("/api/status", Authorization="Basic " + auth)
        self.assertEqual(status, 200)
        self.assertNotIn(password, payload)

    def test_http(self):
        srv = self.start()
        self.assertEqual(self.request("/", Host="example.org")[0], 403)
        self.assertEqual(self.request("/data/config.json")[0], 404)
        self.assertEqual(self.request("/api/alerts/1/read", "POST")[0], 403)
        self.assertEqual(self.request("/api/alerts/1/read", "POST", **{"X-Ops-Action": "ack"})[0], 200)
        html = self.request("/")[1]
        self.assertNotIn("__APP_VERSION__", html)
        for name in ("app.js", "styles.css"):
            asset = "/" + name + "?v=" + APP_VERSION
            self.assertIn(asset, html)
            self.assertEqual(self.request(asset)[0], 200)
        self.assertEqual(probe(check(host="127.0.0.1", port=srv.server_port), DEFAULT)["state"], "ok")
        url = srv.self_url + "/unknown"
        self.assertEqual(probe(check(url=url), DEFAULT)["state"], "down")
        self.assertEqual(probe(check(url=url, statuses=[404]), DEFAULT)["state"], "ok")
        self.addCleanup(srv.stop.set)
        worker = threading.Thread(target=srv.collect, daemon=True)
        worker.start()
        for _ in range(100):
            if srv.snapshot["ts"]:
                break
            time.sleep(0.02)
        srv.stop.set()
        worker.join(3)
        payload = json.loads(self.request("/api/status")[1])
        self.assertFalse(payload["stale"])
        self.assertEqual(payload["rows"][0]["state"], "ok")
        self.assertEqual(probe(srv.cfg["checks"][0], DEFAULT)["state"], "ok")
