import copy
from datetime import timedelta
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from research.genesis import forward as f
from research.genesis import prospective_scorecard as sc
from research.genesis.ensemble import MODELS
from research.genesis.observed_benchmark import LABEL


class ScorecardTests(unittest.TestCase):
    now = f.timestamp("2030-06-01T14:00:00Z")

    def fixture(self, start, i, split="PILOT", y=0):
        match = dict(id=f"fixture-{i}", league="bl1", sport="football", format="REGULATION_90",
                     home=f"home-{i}", away=f"away-{i}", competition_profile="MEN", kickoff=f.z(start))
        cutoff = f.z(start - timedelta(minutes=5))
        report = dict(schema="genesis-observed-cohort-v1", scope=LABEL,
                      sports=dict(match=match, as_of=cutoff, synthetic=True, history=[{"synthetic": True}]),
                      result=dict(match=match, as_of=cutoff, synthetic=True, comparison=dict(
                          cohort_digest="e"*64, cohort_size=1, cutoff=cutoff, status="RAW_ALL_MODELS",
                          calibration="UNCALIBRATED", performance_claim=False,
                          models=[dict(model=m, status="RAW", outcomes=dict(HOME=.5+j*.1, DRAW=.2,
                                      AWAY=.3-j*.1 if j < 3 else .05))
                                  for j, m in enumerate(MODELS)])))
        report["result"]["comparison"]["models"][3]["outcomes"] = dict(HOME=.7,DRAW=.2,AWAY=.1)
        receipt = dict(status="FINAL_REGULATION_90", match=match, synthetic=True)
        proof = (b'provider', b'official')
        for k, raw in zip(("provider", "dfl"), proof):
            receipt[k] = dict(url=f"https://{k}.example/{i}", observed_at=f.z(start+timedelta(hours=2)),
                              score=([2,1],[1,1],[1,2])[y], sha256=f.sha(raw))
        return report, receipt, proof, split

    def validate(self, args):
        report, receipt, proof, split = args
        content = dict(report, report_hash=f.digest(report))
        raw = f.dump(content).encode()
        return sc.pair(raw, f.dump(receipt).encode(), *proof, now=self.now,
                       pins={f.sha(raw):(report["sports"]["match"]["id"],split)}, synthetic=True)

    def sample(self):
        return self.fixture(self.now-timedelta(hours=3),1)

    def test_four_metrics_same_result_no_small_sample_aggregate(self):
        row = self.validate(self.sample())
        out = sc.evaluate_pairs([row], synthetic=True)
        self.assertEqual(out["status"], "PILOT_ONLY_INSUFFICIENT")
        self.assertEqual(set(out["per_fixture"][0]["scores"]),set(MODELS))
        self.assertEqual(out["counts"]["PILOT"],1)
        self.assertIsNone(out["aggregate"])
        self.assertIsNone(out["ensemble"])
        self.assertFalse(out["performance_claim"])

    def test_future_early_disagreement_and_missing_paired_model(self):
        for flag in ("future", "early", "disagree", "unmatched"):
            with self.subTest(flag=flag):
                args = self.sample()
                r, ft, _, _ = args
                if flag == "future": ft["provider"]["observed_at"] = f.z(self.now + timedelta(seconds=1))
                if flag == "early": ft["provider"]["observed_at"] = f.z(self.now - timedelta(hours=2))
                if flag == "disagree": ft["provider"]["score"] = [1,0]
                if flag == "unmatched": r["result"]["comparison"]["models"].pop()
                with self.assertRaises(ValueError):
                    self.validate(args)

    def test_forbidden_swap_and_duplicate_physical_game(self):
        r,ft,proof,split = self.sample()
        with self.assertRaisesRegex(ValueError,"evidence bytes"):
            self.validate((r,ft,proof[::-1],split))
        row = self.validate(self.sample())
        duplicate = copy.deepcopy(row)
        duplicate["id"] = "different-id"
        with self.assertRaisesRegex(ValueError,"duplicate fixture"):
            sc.evaluate_pairs([row, duplicate], synthetic=True)

    def test_receipt_order_and_train_calibration_unchanged_by_holdout(self):
        start = self.now - timedelta(days=100)
        rows = [self.validate(self.fixture(start+timedelta(days=i),i,s,y=i%3))
                for i,s in enumerate(["TRAIN"]*30+["CALIBRATION"]*20+["HOLDOUT"]*30)]
        out = sc.evaluate_pairs(rows, synthetic=True)
        self.assertEqual(out["status"],"HOLDOUT_DIAGNOSTIC")
        second = copy.deepcopy(rows)
        for row in second[50:51]:
            row["outcome"] = {"HOME":"DRAW","DRAW":"AWAY","AWAY":"HOME"}[row["outcome"]]
        changed = sc.evaluate_pairs(second, synthetic=True)
        for k in ("train_digest","calibration_digest","weights","temperature"):
            self.assertEqual(out["ensemble"][k],changed["ensemble"][k])
        self.assertNotEqual(out["aggregate"],changed["aggregate"])
        second[29]["received_at"] = second[30]["cutoff"]
        with self.assertRaisesRegex(ValueError,"not closed"):
            sc.evaluate_pairs(second, synthetic=True)

    def test_cli_invalid_batch_creates_no_output(self):
        with TemporaryDirectory() as td:
            batch=Path(td)/"batch.json"
            batch.write_text('{"entries":[{"forecast":"x","ft":"ft","provider_capture":"p","official_extract":"o"}]}')
            cmd=[sys.executable,"-m","research.genesis.prospective_scorecard",str(batch)]
            p=subprocess.run(cmd,capture_output=True)
            self.assertEqual((p.returncode,p.stdout),(2,b""))
            self.assertEqual(list(Path(td).iterdir()),[batch])

    def test_provider_requires_exact_finished_regulation_fixture(self):
        match = self.sample()[0]["sports"]["match"].copy()
        match.update(id="oldb:bl1:2026:9000", home="2", away="3")
        raw = dict(matchID=9000, leagueSeason=2026, leagueShortcut="bl1", team1=dict(teamId=2),
                   team2=dict(teamId=3), matchDateTimeUTC=match["kickoff"], matchIsFinished=True,
                   matchResults=[dict(resultTypeKind="HalfTime", pointsTeam1=1, pointsTeam2=0),
                                 dict(resultTypeKind="After90Minutes", pointsTeam1=4, pointsTeam2=1)])
        sc.verify_provider_capture(f.dump([raw]).encode(), match, [4,1])
        with self.assertRaisesRegex(ValueError,"uniquely reproduced"):
            sc.verify_provider_capture(f.dump([raw]).encode(), match, [1,0])
        raw["matchIsFinished"] = False
        with self.assertRaisesRegex(ValueError,"completed pinned fixture"):
            sc.verify_provider_capture(f.dump([raw]).encode(), match, [4,1])
