"""Process-level tests for the GENESIS worker, synthetic only."""
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from research.genesis import forward as f
from research.genesis.dashboard import worker_status
from test_genesis_forecast import fixture


class WorkerTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.job = self.root / "inbox" / "fixture"
        self.job.mkdir(parents=True)
        self.status = self.root / "status.json"
        self.ledger = self.root / "journal.sqlite3"

    def args(self, *extra):
        return [sys.executable, "-m", "research.genesis.worker",
                "--inbox", str(self.job.parent), "--ledger", str(self.ledger),
                "--status", str(self.status), "--interval", "5", *extra]

    def once(self, *extra, code=0):
        result = subprocess.run(self.args("--once", *extra), capture_output=True, text=True)
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        return json.loads(result.stdout) if result.stdout else None

    def put_inputs(self, historical=False):
        sport = fixture()
        now = f.clock()
        if not historical:
            sport["as_of"] = f.z(now - timedelta(minutes=1))
            sport["match"]["kickoff"] = f.z(now + timedelta(hours=2))
            sport["history"][0].update(kickoff=f.z(now - timedelta(days=2, hours=3)),
                                       finished_at=f.z(now - timedelta(days=2, hours=1)),
                                       received_at=f.z(now - timedelta(days=2)))
        schedule = dict(synthetic=True, match=sport["match"], **{
            kind: {"url": f"https://{kind}.example/fixture", "observed_at": sport["as_of"],
                   "sha256": "a" * 64} for kind in ("provider", "dfl")})
        raws = [f.dump(data).encode() for data in (sport, schedule)]
        for name, raw in zip(("sports", "schedule"), raws):
            (self.job / (name + ".json")).write_bytes(raw)
        return sport, schedule, raws

    def wait_receipt(self, count, process):
        until = monotonic() + 12
        while monotonic() < until and process.poll() is None:
            if self.status.exists():
                try:
                    obj = json.loads(self.status.read_bytes())
                    if obj["outcomes"] == count:
                        return obj
                except (PermissionError, FileNotFoundError):
                    pass
            sleep(.08)
        self.fail(f"expected {count}; exit={process.poll()}")

    @staticmethod
    def stop(process):
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)

    def test_live_loop_releases_os_lock_after_forced_stop_and_preserves_seal(self):
        process = subprocess.Popen(self.args("--allow-synthetic"))
        self.addCleanup(self.stop, process)
        empty = self.wait_receipt({"WAITING_INPUT": 1}, process)
        self.assertEqual(empty["status"], "CHECKED")
        self.put_inputs()
        sealed = self.wait_receipt({"SEALED": 1}, process)
        self.assertGreater(sealed["poll_finished_at"], empty["poll_finished_at"])
        self.once("--allow-synthetic", code=2)
        self.stop(process)
        result = self.once("--allow-synthetic")
        self.assertEqual(result["outcomes"], {"AWAITING_FT": 1})
        self.assertEqual(result, json.loads(self.status.read_bytes()))
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertEqual(db.execute("SELECT stage, COUNT(*) FROM records GROUP BY stage").fetchall(),
                             [("seal", 1)])

    def test_score_after_restart_once_and_refuse_ft_change(self):
        sport, schedule, raws = self.put_inputs(historical=True)
        self.assertEqual(self.once("--allow-synthetic", code=1)["outcomes"], {"MISSED_CUTOFF": 1})
        # Deliberate synthetic seed; no production paths can backdate a seal.
        result = f.build_seal(*raws, f.timestamp("2000-01-01T12:05:00Z"))
        with closing(f.open_ledger(self.ledger)) as db:
            from research.genesis.cycle import archive
            archive(db, *raws)
            f.register(db, "seal", sport["match"], True, result)
        ft = dict(schedule, status="FINAL_REGULATION_90")
        for kind in ("provider", "dfl"):
            ft[kind] = dict(ft[kind], observed_at="2000-01-02T13:30:00Z", score=[1, 0])
        (self.job / "ft.json").write_bytes(f.dump(ft).encode())
        with self.subTest("synthetic opt-in"):
            self.assertEqual(self.once(code=1)["outcomes"], {"SYNTHETIC_DISABLED": 1})
        self.assertEqual(self.once("--allow-synthetic")["outcomes"], {"SCORED": 1})
        self.assertEqual(self.once("--allow-synthetic")["outcomes"], {"ALREADY_SCORED": 1})
        ft["provider"]["score"] = [2, 0]
        (self.job / "ft.json").write_bytes(f.dump(ft).encode())
        self.assertEqual(self.once("--allow-synthetic", code=1)["outcomes"],
                         {"COMPLETED_INPUT_CHANGED": 1})
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertEqual(db.execute("SELECT stage, COUNT(*) FROM records GROUP BY stage").fetchall(),
                             [("score", 1), ("seal", 1)])

    def test_dashboard_only_exposes_finished_receipt(self):
        self.assertEqual(worker_status(self.status)["status"], "NO_RECEIPT")
        expected = self.once()
        shown = worker_status(self.status)
        self.assertEqual(shown, {"status": "CHECKED", "outcomes": {"WAITING_INPUT": 1},
                                 "at": expected["poll_finished_at"]})
        self.status.write_bytes(b"!" * 8193)
        self.assertEqual(worker_status(self.status)["status"], "BAD_RECEIPT")

    def test_status_cannot_replace_database_or_live_inbox_artifact(self):
        self.once("--status", str(self.ledger), code=2)
        self.once("--status", str(self.job / "sports.json"), code=2)
        self.assertFalse(self.ledger.exists())
        self.assertEqual(list(self.job.iterdir()), [])
