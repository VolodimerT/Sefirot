"""Operational staging smoke through real HTTPS listener, with isolated synthetic data."""
import base64
import json
from datetime import timedelta
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from research.genesis import forward as f
from test_genesis_forecast import fixture


class OwnerStagingTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which("openssl"):
            self.skipTest("OpenSSL CLI unavailable for disposable test certificate")
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cert = self.root / "test.crt"
        self.key = self.root / "test.key"
        self.password = self.root / "password"
        self.password.write_text(secrets.token_urlsafe(40), encoding="ascii")
        self.secret_header = "Basic " + base64.b64encode(b"owner:" + self.password.read_bytes()).decode()
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(self.key), "-out", str(self.cert)], check=True, capture_output=True)
        self.tls = ssl.create_default_context(cafile=str(self.cert))
        self.ledger = self.root / "stage.sqlite3"
        self.proc = None
        self.addCleanup(self.stop)

    def command(self):
        return [sys.executable, "-m", "research.genesis.dashboard", "--bind", "0.0.0.0",
                "--ledger", str(self.ledger)]

    def start(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.origin = f"https://127.0.0.1:{port}"
        self.proc = subprocess.Popen(self.command() + [
            "--port", str(port), "--staging-origin", self.origin, "--tls-cert", str(self.cert),
            "--tls-key", str(self.key), "--staging-password-file", str(self.password)
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        line = self.proc.stdout.readline()
        if not line and self.proc.poll() is not None:
            self.fail(self.proc.stderr.read())
        self.assertIn(self.origin, line)

    def stop(self):
        if self.proc:
            if self.proc.poll() is None:
                self.proc.terminate()
            self.proc.wait(timeout=5)
            self.proc.stdout.close()
            self.proc.stderr.close()
            self.proc = None

    def request(self, path, payload=None, *, auth=True, origin=None, code=200):
        request = Request(self.origin + path)
        if auth:
            request.add_header("Authorization", self.secret_header)
        if payload is not None:
            request.data = json.dumps(payload).encode()
            request.add_header("Content-Type", "application/json")
            request.add_header("Origin", self.origin if origin is None else origin)
        try:
            response = urlopen(request, context=self.tls, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            self.assertEqual(response.code, code)
            if code == 401:
                self.assertIn("Basic", response.headers["WWW-Authenticate"])
            return response.read()

    def test_bind_without_credentials_and_tls_refuses_to_start(self):
        result = subprocess.run(self.command(), capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn("requires HTTPS", result.stderr)
        self.assertFalse(self.ledger.exists())

    def test_phone_route_owner_auth_seal_score_restart(self):
        self.start()
        for path in ("/", "/app.js", "/api/journal"):
            self.request(path, auth=False, code=401)
        self.assertIn(b"<h1>GENESIS</h1>", self.request("/"))
        self.assertFalse(self.ledger.exists())
        future = fixture()
        now = f.clock()
        future.update(as_of=f.z(now-timedelta(minutes=1)))
        future["match"].update(id="staging-future", kickoff=f.z(now+timedelta(hours=2)))
        future["history"][0].update(kickoff=f.z(now-timedelta(days=2,hours=3)),
                                    finished_at=f.z(now-timedelta(days=2,hours=1)),
                                    received_at=f.z(now-timedelta(days=2)))
        def schedule(sports):
            return dict(synthetic=True, match=sports["match"],
                        **{key: dict(observed_at=sports["as_of"], sha256="a"*64,
                                     url=f"https://{key}.example/match")
                           for key in ("provider","dfl")})
        call = dict(action="seal", sports=f.dump(future), schedule=f.dump(schedule(future)))
        self.request("/api/action", call, auth=False, code=401)
        self.request("/api/action", call, origin="https://different.example", code=403)
        self.assertFalse(self.ledger.exists())
        sealed = json.loads(self.request("/api/action", call))
        self.assertEqual(sealed["status"], "SEALED")

        # Historical synthetic control is seeded with its test clock. It is not live.
        previous = fixture()
        prior = f.build_seal(f.dump(previous).encode(), f.dump(schedule(previous)).encode(),
                             f.timestamp("2000-01-01T12:05:00Z"))
        db = f.open_ledger(self.ledger)
        try:
            f.register(db, "seal", previous["match"], True, prior)
        finally:
            db.close()
        final = dict(schedule(previous), status="FINAL_REGULATION_90")
        for key in ("provider", "dfl"):
            final[key].update(observed_at="2000-01-02T13:30:00Z", score=[2,1])
        payload = dict(action="score", ft=f.dump(final))
        response = json.loads(self.request("/api/action", payload))
        self.assertEqual(response["regulation_score"], [2,1])
        self.assertTrue(response["synthetic"])
        first = json.loads(self.request("/api/journal"))
        self.stop()
        self.start()
        self.assertEqual(len(first["local"]), 2)
        self.assertEqual(json.loads(self.request("/api/journal")), first)
        self.request("/api/action", call, code=422)
        self.request("/api/action", payload, code=422)
