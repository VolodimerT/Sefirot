"""Status must not infer liveness or evidence admission from queued folders."""
import json
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from test_bridge import b, req, f

class StatusTests(TestCase):
    def test_no_false_pending_counts_or_automatic_admission(self):
        with TemporaryDirectory() as root:
            data, _, inbox = b.state(root)
            (inbox / "example").mkdir()
            info = req(root, "autopilot_status")
            self.assertIsNone(info["pending_jobs"])
            self.assertEqual(info["job_folders_observed"], 1)
            self.assertFalse(info["automatic_seal_allowed_for_single_source"])
            self.assertTrue(info["second_source_required"])
            self.assertNotIn("running", info)
            (data / "worker-status.json").write_text(json.dumps({
                "mode": "semiautomatic_inbox", "status": "CHECKED", "outcomes": {
                    "ALREADY_SCORED": 2, "AWAITING_FT": 1},
                "poll_finished_at": f.z(f.clock())
            }), encoding="utf-8")
            info = req(root, "autopilot_status")
            self.assertEqual(info["pending_jobs"], 1)
            self.assertEqual(info["last_poll"]["outcomes"]["ALREADY_SCORED"], 2)
            self.assertEqual(info["status"], "SECOND_SOURCE_REQUIRED")

if __name__ == "__main__":
    main()
