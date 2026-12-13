"""Run: PYTHONPATH=<checkout>/android/app/src/main/python python test_openliga_native.py."""
import json
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import android_openliga as a


def main():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        assert a.sync(root)["status"] == "OPENLIGA_WATCH_DISABLED"
        a.watch(root, 2026, 13)
        calls = []
        row = dict(leagueShortcut="bl1", leagueSeason=2026, group={"groupOrderID": 13},
                   matchID=123, team1={"teamId": 1}, team2={"teamId": 2},
                   matchDateTimeUTC="2026-12-13T12:00:00Z", matchIsFinished=False,
                   matchResults=[])
        raw = json.dumps([row]).encode()

        def transport(url, etag):
            calls.append((url, etag))
            return 200, {}, b'"2026-12-12T19:43:27.533"' if "getlastchangedate" in url else raw

        initial = a.sync(root, transport)
        assert initial["status"] == "CAPTURED" and initial["gate"] == "SECOND_SOURCE_REQUIRED"
        assert initial["source"]["sha256"] == a.f.sha(raw)
        assert a.f.timestamp(initial["source"]["observed_utc"]) <= a.f.clock()
        assert "ODbL" in initial["attribution"]
        assert list((root/"openliga-cache").rglob(a.f.sha(raw)+".json"))[0].read_bytes() == raw
        assert len(initial["fixtures"]) == 1 and "matchResults" not in initial["fixtures"][0]
        assert a.sync(root, transport)["status"] == "WAIT_COOLDOWN"
        assert len(calls) == 2 and "getlastchangedate" in calls[0][0] and "getmatchdata" in calls[1][0]
        clock = a.f.clock()
        # Across the cooldown, switching the day within the same league cannot burst.
        a.watch(root, 2026, 14)
        assert a.sync(root, transport)["status"] == "WAIT_COOLDOWN" and len(calls) == 2
        a.watch(root, 2026, 13)
        with patch.object(a.f, "clock", return_value=clock+timedelta(hours=7)):
            unchanged = a.sync(root, transport)
            assert unchanged["status"] == "PROVIDER_UNCHANGED"
            assert unchanged["source"] == initial["source"] and len(calls) == 3
        with patch.object(a.f, "clock", return_value=clock+timedelta(hours=14)):
            limited = a.sync(root, lambda *args: (429, {"Retry-After":"90000"}, None))
            assert limited["status"] == "WAIT_HTTP"
            assert (a.f.timestamp(limited["next_attempt_utc"])-a.f.clock()).total_seconds() >= 90_000
            assert len(calls) == 3
        assert not (root/"inbox").exists() and not (root/"history.sqlite3").exists()
        a.stop(root)
        assert a.sync(root, transport)["status"] == "OPENLIGA_WATCH_DISABLED"
        print("PASS opt-in, markers, exact bytes SHA UTC, global cooldown, unchanged marker, Retry-After, attribution and no forecasting writes")


if __name__ == "__main__":
    main()
