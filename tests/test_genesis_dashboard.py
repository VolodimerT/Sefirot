"""Exercise browser-facing HTTP contract in a fresh process per restart."""
import base64
import shutil
from contextlib import closing
from datetime import timedelta
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import unittest

from research.genesis import forward as f
from test_genesis_forecast import fixture


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger = Path(self.tmp.name) / "ledger.sqlite3"
        self.proc = None
        self.addCleanup(self.stop)
        self.start()

    def start(self):
        self.proc = subprocess.Popen([sys.executable, "-m", "research.genesis.dashboard", "--port", "0",
                                      "--ledger", str(self.ledger)], stdout=subprocess.PIPE, text=True,
                                     stderr=subprocess.DEVNULL)
        line = self.proc.stdout.readline()
        self.assertIn("http://127.0.0.1:", line)
        self.origin = line.split()[-1].rstrip("/")

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()
            self.proc.wait(timeout=5)
            self.proc.stdout.close()
            self.proc = None

    def call(self, path, payload=None, *, origin=None, code=200):
        request = Request(self.origin + path)
        if payload is not None:
            request.data = json.dumps(payload).encode()
            request.add_header("Content-Type", "application/json")
            request.add_header("Origin", self.origin if origin is None else origin)
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            self.assertEqual(response.code, code)
            return response.read()

    def test_modes_no_writes_declared_unavailable_fits(self):
        self.assertIn(b"SEFIROT", self.call("/"))
        for label, mode in [("STANDARD", "quick"), ("ADVANCED", "standard"),
                            ("EXPERT", "deep"), ("GENESIS", "research")]:
            result = json.loads(self.call("/api/action", {"action": "run", "mode": label,
                                                         "sports": f.dump(fixture())}))
            self.assertEqual(result["mode"], mode)
            self.assertTrue(result["synthetic"])
        self.assertEqual(result["matched_comparison"]["status"], "INCOMPLETE")
        self.assertFalse(self.ledger.exists())

    def test_future_seal_restart_duplicate_rejected(self):
        now = f.clock()
        sport = fixture()
        sport["as_of"] = f.z(now - timedelta(minutes=1))
        sport["match"]["kickoff"] = f.z(now + timedelta(hours=2))
        h = sport["history"][0]
        h.update(kickoff=f.z(now - timedelta(days=2, hours=3)),
                 finished_at=f.z(now - timedelta(days=2, hours=1)),
                 received_at=f.z(now - timedelta(days=2)))
        receipt = {"observed_at": sport["as_of"], "sha256": "a" * 64}
        schedule = {"match": sport["match"], "synthetic": True,
                    **{key: dict(receipt, url=f"https://{key}.example/match") for key in ("provider", "dfl")}}
        sport_raw = json.dumps(sport, indent=2)
        payload = {"action": "seal", "sports": sport_raw, "schedule": f.dump(schedule)}
        self.assertEqual(json.loads(self.call("/api/action", payload))["status"], "SEALED")
        with closing(sqlite3.connect(self.ledger)) as db:
            record, = db.execute("SELECT record FROM records").fetchone()
        self.assertEqual(f.read(record)["input_bytes_sha256"], f.sha(sport_raw.encode()))
        self.stop()
        self.start()
        result = json.loads(self.call("/api/journal"))
        self.assertEqual(len(result["local"]), 1)
        self.assertEqual(result["local"][0]["state"], "Локальная печать")
        self.assertIn(b"duplicate seal", self.call("/api/action", payload, code=422))
        self.assertEqual(self.call("/api/journal"), f.dump(result).encode())

    def test_http_score_exact_real_runner_with_synthetic_fixture(self):
        sport = fixture()
        old_time = f.timestamp("2000-01-01T12:05:00Z")
        stamp = {"observed_at": sport["as_of"], "sha256": "a" * 64}
        schedule = {"match": sport["match"], "synthetic": True,
                    **{k: dict(stamp, url=f"https://{k}.example/test") for k in ("provider", "dfl")}}
        seal = f.build_seal(f.dump(sport).encode(), f.dump(schedule).encode(), old_time)
        db = f.open_ledger(self.ledger)
        try:
            f.register(db, "seal", sport["match"], True, seal)
        finally:
            db.close()
        ft = dict(schedule, status="FINAL_REGULATION_90")
        for key in ("provider", "dfl"):
            ft[key] = dict(ft[key], observed_at="2000-01-02T13:30:00Z", score=[1, 0])
        obj = {"action": "score", "ft": json.dumps(ft, indent=2)}
        report = json.loads(self.call("/api/action", obj))
        self.assertEqual(report["outcome"], "HOME")
        self.assertEqual(report["ft_sha256"], f.sha(obj["ft"].encode()))
        for _ in range(2):
            self.assertEqual(json.loads(self.call("/api/journal"))["local"][0]["score"], report)
            self.stop()
            self.start()
        self.assertIn(b"duplicate score", self.call("/api/action", obj, code=422))

    def test_served_ui_preserves_utf8_bom_for_seal_and_score(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node is required for the served-JavaScript regression")
        sport = fixture()
        stamp = {"observed_at": sport["as_of"], "sha256": "a" * 64}
        old_schedule = {"match": sport["match"], "synthetic": True,
                        **{k: dict(stamp, url=f"https://{k}.example/test") for k in ("provider", "dfl")}}
        old = f.build_seal(f.dump(sport).encode(), f.dump(old_schedule).encode(),
                           f.timestamp("2000-01-01T12:05:00Z"))
        db = f.open_ledger(self.ledger)
        try:
            f.register(db, "seal", sport["match"], True, old)
        finally:
            db.close()
        ft = dict(old_schedule, status="FINAL_REGULATION_90")
        for key in ("provider", "dfl"):
            ft[key] = dict(ft[key], observed_at="2000-01-02T13:30:00Z", score=[1, 0])
        sport = fixture()
        now = f.clock()
        sport["as_of"] = f.z(now - timedelta(minutes=1))
        sport["match"].update(id="bom-future", kickoff=f.z(now + timedelta(hours=2)))
        sport["history"][0].update(kickoff=f.z(now - timedelta(days=2, hours=3)),
                                   finished_at=f.z(now - timedelta(days=2, hours=1)),
                                   received_at=f.z(now - timedelta(days=2)))
        stamp["observed_at"] = sport["as_of"]
        schedule = {"match": sport["match"], "synthetic": True,
                    **{k: dict(stamp, url=f"https://{k}.example/test") for k in ("provider", "dfl")}}
        def blob(obj):
            return json.dumps(obj, ensure_ascii=False, indent=2).replace("\n", "\r\n").encode("utf-8-sig")
        sraw, craw, fraw = map(blob, (sport, schedule, ft))
        raw = dict(sports=sraw, schedule=craw, ft=fraw, invalid=sraw + bytes([255]))
        payload = {k: base64.b64encode(v).decode("ascii") for k, v in raw.items()}
        arg = Path(self.tmp.name) / "inputs.json"
        arg.write_text(json.dumps(dict(payload, ft_sha256=f.sha(fraw))))
        script = Path(__file__).with_name("genesis_dashboard_upload.cjs")
        p = subprocess.run([node, str(script), self.origin, str(arg)], capture_output=True, text=True, timeout=15)
        self.assertEqual(p.returncode, 0, p.stderr)
        with closing(sqlite3.connect(self.ledger)) as db:
            stored, = db.execute("SELECT record FROM records WHERE source_id='synthetic:bom-future'").fetchone()
        rec = f.read(stored)
        self.assertEqual(rec["input_bytes_sha256"], f.sha(sraw))
        self.assertEqual(rec["schedule_bytes_sha256"], f.sha(craw))

    def test_origin_and_unexpected_input_are_denied(self):
        req = {"action": "run", "mode": "STANDARD", "sports": '{"synthetic":true,"synthetic":false}'}
        self.call("/api/action", req, origin="http://different.invalid", code=403)
        self.assertIn(b"duplicate JSON key", self.call("/api/action", req, code=422))
        self.assertFalse(self.ledger.exists())


if __name__ == "__main__":
    unittest.main()
