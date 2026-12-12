import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from research.genesis.forward import read, sha
from research.genesis.statsbomb_xg import BASE, LOCAL_USE, TERMS, retrospective
from sefirot.contracts import time


def event(n, goal, nearby):
    return {"type": {"name": "Shot"}, "period": 1, "timestamp": "00:04:54.021", "id": f"toy-shot-{n}",
            "location": [112 if nearby else 84, 40], "shot": {
                "type": {"name": "Open Play"}, "outcome": {"name": "Goal" if goal else "Saved"},
                # A proprietary xG hint must not enter our estimator.
                "statsbomb_xg": 0.99,
            }}


class StatsBombOfflineTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.doc = dict(schema="genesis-statsbomb-archive-v1", synthetic=True, source=dict(
            commit="a"*40, terms_url=TERMS, terms_sha256="b"*64, use_declaration=LOCAL_USE),
            kickoff_split="2025-01-04T12:00:00Z", captured_as_of="2026-01-02T21:00:00Z", matches=[])
        for i in range(1, 7):
            self.doc["matches"].append(dict(
                match_id=str(i), kickoff_utc=f"2025-01-0{i}T12:00:00Z",
                kickoff_source_url="https://example.invalid/fixture",
                events_url=BASE+"a"*40+f"/data/events/{i}.json",
                archive_observed_at="2026-01-01T21:00:00Z", events_sha256="",
            ))
            self.save(i, [event(n, n < 4, n < 6) for n in range(10)] + [
                {"type": {"name": "Half End"}, "period": 2},
                {**event(10, True, True), "period": 3},
            ])

    def save(self, i, obj):
        p = self.dir / f"{i}.json"
        p.write_text(json.dumps(obj))
        self.doc["matches"][i-1]["events_sha256"] = sha(p.read_bytes())

    def result(self):
        return retrospective(self.doc, self.dir, time("2026-01-03T00:00:00Z"))

    def test_replays_same_estimator_with_late_receipts_but_not_point_in_time(self):
        r = self.result()
        self.assertEqual(r["status"], "EVALUATED")
        self.assertEqual((r["training_shots"], r["holdout_shots"]), (30, 30))
        self.assertEqual(r["excluded"]["NOT_REGULATION_PERIOD"], 6)
        self.assertIs(r["prospective_proof"], False)
        self.assertEqual(r["chronology"], "MATCH_KICKOFF_SPLIT_ONLY_NOT_POINT_IN_TIME_AVAILABILITY")
        self.assertNotIn("predictions", r)
        self.assertNotIn("toy-shot", json.dumps(r))
        self.assertLess(r["metrics"]["geometry_xg"]["log_loss"],
                        r["metrics"]["training_global_rate"]["log_loss"])

    def test_after_split_labels_do_not_change_fit(self):
        r = self.result()
        for i in (4, 5, 6):
            rows = json.loads((self.dir / f"{i}.json").read_text())
            for row in rows[:10]:
                row["shot"]["outcome"]["name"] = ("Saved" if row["shot"]["outcome"]["name"] == "Goal"
                                                   else "Goal")
            self.save(i, rows)
        r2 = self.result()
        self.assertEqual(r["fit_sha256"], r2["fit_sha256"])
        self.assertNotEqual(r["metrics"], r2["metrics"])

    def test_mismatched_raw_hash_is_rejected(self):
        (self.dir / "1.json").write_text("[]")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.result()

    def test_match_url_and_receipt_fail_closed(self):
        rec = self.doc["matches"][0]
        url = rec["events_url"]
        rec["events_url"] = "https://example.invalid/1.json"
        with self.assertRaisesRegex(ValueError, "not pinned"):
            self.result()
        rec["events_url"] = url
        rec["archive_observed_at"] = "2025-01-01T12:01:00Z"
        with self.assertRaisesRegex(ValueError, "receipt precedes"):
            self.result()

    def test_regulation_end_is_required(self):
        self.save(1, [event(0, True, True)])
        with self.assertRaisesRegex(ValueError, "no end of regulation"):
            self.result()

    def test_cli(self):
        m = self.dir / "manifest.json"
        m.write_text(json.dumps(self.doc))
        stdout = subprocess.check_output([sys.executable, "-m", "research.genesis.statsbomb_xg",
                                          str(m), "--events-dir", str(self.dir)])
        self.assertEqual(read(stdout), self.result())
