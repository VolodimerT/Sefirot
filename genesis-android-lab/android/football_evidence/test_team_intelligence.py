from datetime import date, datetime, timezone
from pathlib import Path
import os
import json
import sqlite3
import unittest

from team_intelligence import archive_profile, date_proxy_profile

A, B, C = ('openfootball:de.1:' + i for i in ('a','b','c'))
SHA = 'a'*64


def row(id, dt, home=A, away=B, ft=(1,0), ht=(0,0)):
    return dict(league='de.1', scope='CC0_HISTORICAL_RESEARCH_ONLY', status='HISTORICAL_FT_AS_REPORTED',
                match_date=dt, match_id='openfootball:de.1:' + id, source_sha256=SHA,
                home_team_id=home, away_team_id=away, ft=ft, ht=ht)


class TeamIntelligenceTests(unittest.TestCase):
    def test_date_bound_and_same_date_atomic(self):
        r = [row('early', '2025-01-01', B,C), row('two', '2025-01-02', B,C),row('three','2025-01-03',B,C),
             row('game','2025-01-04'), row('same-day','2025-01-04',B,C,ft=(30,0)),
             row('future','2025-01-06',ft=(30,0))]
        p = date_proxy_profile(r,A,date(2025,1,5))
        q = date_proxy_profile(r[:4] + [row('same-day','2025-01-04',B,C,ft=(0,30))],A,date(2025,1,5))
        self.assertEqual(p,q)
        obs = p['recent']['observations'][0]
        self.assertEqual(obs['opponent_prior_matches'],3)
        self.assertGreater(obs['adjusted_points'],3)
        self.assertIsNone(p['recent']['adjusted']['opponent_adjusted_ppg'])
        self.assertEqual(p['overall']['matches'],1)
        self.assertFalse(p['training_eligible'])

    def test_home_away_ht_context_and_missing_event(self):
        p = date_proxy_profile([row('a','2025-01-01',A,B,(2,1),(1,1)),
                                row('b','2025-01-02',B,A,(1,0),(1,0)),
                                row('c','2025-01-03',B,A,(0,1),(1,0))], A,date(2025,1,4))
        self.assertEqual(p['home']['wins'],1)
        self.assertEqual(p['away']['points'],3)
        self.assertEqual(p['game_context']['matches_with_halftime'],2)
        self.assertEqual(p['game_context']['by_halftime_state']['trailing_at_half']['matches'],1)
        self.assertEqual(p['coverage']['pressing'],'MISSING_EVENT_DATA')

    def test_db_receipt_boundary_and_no_writes(self):
        db=sqlite3.connect(':memory:')
        try:
            db.executescript('''CREATE TABLE genesis_team_archive_match(
            id,kickoff,home,away,hg,ag,receipt_sha,season);
            CREATE TABLE genesis_team_archive_receipt(sha, observed, available, season);''')
            db.execute('INSERT INTO genesis_team_archive_receipt VALUES (?,?,?,?)',
                       (SHA,'2026-01-02T14:00:00.123Z','2026-01-02T15:00:00Z',2025))
            db.execute('INSERT INTO genesis_team_archive_match VALUES(?,?,?,?,?,?,?,?)',
                       ('a','2026-01-01T12:00:00Z','1','2',2,1,SHA,2025))
            db.commit()
            db.execute('PRAGMA query_only=ON')
            before=archive_profile(db,'1',datetime(2026,1,2,14,59,59,tzinfo=timezone.utc))
            after=archive_profile(db,'1',datetime(2026,1,2,15,tzinfo=timezone.utc))
            self.assertEqual(before['overall']['matches'],0)
            self.assertEqual(after['overall']['matches'],1)
            self.assertEqual(after['game_context']['status'],'MISSING_HALFTIME_SCORES')
            with self.assertRaises(ValueError):
                archive_profile(db,'1',datetime(2026,1,2,15))
        finally:
            db.close()

    def test_duplicate_rejected(self):
        a = row('double','2025-01-01')
        with self.assertRaisesRegex(ValueError,'duplicate'):
            date_proxy_profile([a,a], A,date(2025,1,2))

    def test_real_pinned_history(self):
        data = Path(os.environ.get('OPENFOOTBALL_HISTORY', 'historical_ft.jsonl'))
        if not data.exists():
            self.skipTest('real capture not mounted')
        import hashlib
        self.assertEqual(hashlib.sha256(data.read_bytes()).hexdigest(),
                         '547de3393f05c679bc96802f366ea91b76fa86ebfbe77a7184b336b650bf4d40')
        with data.open() as f:
            rows=list(map(json.loads,f))
        team = rows[0]['away_team_id'] # Bayern
        p=date_proxy_profile(rows,team,date(2026,1,1))
        self.assertEqual((p['overall']['matches'],p['overall']['points']),(83,195))
        self.assertEqual(p['recent']['adjusted']['eligible_matches'],8)
        self.assertEqual(p['recent']['adjusted']['opponent_adjusted_ppg'],2.473755)
        self.assertEqual(p['game_context']['matches_with_halftime'],82)
        self.assertFalse(p['corroborated'])
        self.assertNotEqual(p['scope'],'VERIFIED')
