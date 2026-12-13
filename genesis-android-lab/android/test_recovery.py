"""Read-back and refusal tests against the exact bundled Android bridge."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import copy
import json
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_bridge import D, b, f, req, reject


def main():
    now = datetime(2000, 1, 1, 13, tzinfo=timezone.utc)
    later = datetime(2000, 1, 2, 15, tzinfo=timezone.utc)
    proof = lambda kind, at: dict(url="https://test.invalid/" + kind,
                                 observed_at=at, sha256="a" * 64)
    schedule = dict(synthetic=True, match=D["match"], **{
        kind: proof(kind, D["as_of"]) for kind in ("provider", "dfl")})
    ft = dict(copy.deepcopy(schedule), status="FINAL_REGULATION_90")
    for kind in ("provider", "dfl"):
        ft[kind].update(observed_at="2000-01-02T14:00:00Z", score=[2, 1])
    with TemporaryDirectory() as root, TemporaryDirectory() as fresh, TemporaryDirectory() as corrupt:
        with patch.object(f, "clock", return_value=now):
            req(root, "seal", sports=json.dumps(D), schedule=json.dumps(schedule))
        with patch.object(f, "clock", return_value=later):
            req(root, "score", ft=json.dumps(ft))
        original = req(root, "journal")["local"]
        backup = Path(b.backup(root))
        result = json.loads(b.restore(fresh, backup))
        assert result["status"] == "RESTORED" and result["records"] == 2 and result["matches"] == 1
        assert req(fresh, "journal")["local"] == original
        ident = b.state(fresh)[1]
        prev = ident.read_bytes()
        reject(lambda: b.restore(fresh, backup))
        assert ident.read_bytes() == prev
        bad = Path(corrupt) / "bad.sqlite3"
        bad.write_bytes(backup.read_bytes())
        with closing(sqlite3.connect(bad)) as db:
            with db:
                db.execute("UPDATE records SET record_digest=datetime('now') WHERE stage='score'")
        with TemporaryDirectory() as rejected:
            reject(lambda: b.restore(rejected, bad))
            assert not b.state(rejected)[1].exists()
        print("PASS Android restore bridge: valid backup and exact journal replay, nonempty refusal, corrupt backup rejected")


if __name__ == "__main__":
    main()
