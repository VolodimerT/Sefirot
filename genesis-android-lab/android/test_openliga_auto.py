"""No live request: exact transport routes, persistence, date and scope gates."""
import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import android_openliga as a
from android_bridge import dispatch


def test_auto():
    now = datetime(2026, 12, 12, 20, tzinfo=timezone.utc)
    group = b'{"groupName":"13. Spieltag","groupOrderID":13,"groupID":7654}'
    row = dict(leagueShortcut="bl1", leagueSeason=2026, group={"groupOrderID": 13, "groupID": 7654},
               matchID=123, team1={"teamId": 1, "teamName": "Alpha"}, team2={"teamId": 2, "teamName": "Beta"},
               matchDateTimeUTC="2026-12-12T12:00:00Z", matchIsFinished=True,
               matchResults=[{"resultTypeKind":"After90Minutes","pointsTeam1":2,"pointsTeam2":0}])
    rows = a.bridge.json_bytes([row])
    def make_transport(calls, group_bytes=group, body=rows):
        def reply(url, etag):
            calls.append(url)
            return 200, {}, group_bytes if url == a.CURRENT_GROUP else (
                b'"2026-12-12T19:00:00"' if 'getlastchangedate' in url else body)
        return reply
    with tempfile.TemporaryDirectory() as folder, patch.object(a.f, 'clock', return_value=now) as clock:
        root = Path(folder)
        calls = []
        transport = make_transport(calls)
        a.watch(root, 2026, 13)
        assert a.sync(root, transport)['status'] == 'CAPTURED'
        assert len(calls) == 2
        a.watch_automatic(root)
        assert a.sync(root, transport)['status'] == 'WAIT_COOLDOWN'
        assert len(calls) == 2
        clock.return_value += timedelta(hours=7)
        outcome = a.sync(root, transport)
        assert outcome['status'] == 'PROVIDER_UNCHANGED', outcome
        assert outcome['automatic'] is True and outcome['season'] == 2026 and outcome['matchday'] == 13
        assert outcome['gate'] == a.WAIT_GATE and outcome['selection']['sha256'] == a.f.sha(group)
        assert outcome['fixtures'][0]['observed_score'] == [2, 0]
        assert outcome['fixtures'][0]['score_status'] == 'OPENLIGADB_UNCORROBORATED'
        assert outcome['fixtures'][0]['home_name'] == "Alpha"
        assert calls[2:] == [a.CURRENT_GROUP,'https://api.openligadb.de/getlastchangedate/bl1/2026/13']
        assert a.sync(root, transport)['selection'] == outcome['selection']
        assert not (root/'inbox').exists() and not (root/'history.sqlite3').exists()
        assert a.stop(root)['status'] == 'OPENLIGA_WATCH_DISABLED'
        assert a.sync(root, transport)['status'] == 'OPENLIGA_WATCH_DISABLED'
        assert len(calls) == 4
    for badrow in [{**row, "group": {"groupOrderID":13, "groupID":11}},
                   {**row, "matchDateTimeUTC": "2026-07-12T12:00:00Z"}]:
        with tempfile.TemporaryDirectory() as folder, patch.object(a.f, 'clock', return_value=now):
            root = Path(folder)
            a.watch_automatic(root)
            result = a.sync(root, make_transport([], body=a.bridge.json_bytes([badrow])))
            assert result['status'] == 'WAIT_CURRENT_GROUP_MATCH', result
            assert not list(root.rglob('latest.json'))
    with tempfile.TemporaryDirectory() as folder, patch.object(a.f, 'clock', return_value=now):
        root = Path(folder)
        saved = json.loads(dispatch(root, '{"action":"provider_watch","automatic":true}'))
        assert saved['automatic'] is True
        data = root/'genesis'
        assert a.sync(data, make_transport([], group_bytes=b'{"groupOrderID":true,"groupID":1}'))['status'] == 'OPENLIGA_UNAVAILABLE'
        assert not (data/a.AUTO_SELECTION).exists()
    assert a.season_start(datetime(2026, 6, 30, 21, 59, tzinfo=timezone.utc)) == 2025
    assert a.season_start(datetime(2026, 6, 30, 22, tzinfo=timezone.utc)) == 2026
    print("PASS GENESIS 0.2 automatic group selection; retained rate limit, scope and no evidence promotion")


if __name__ == '__main__':
    test_auto()
