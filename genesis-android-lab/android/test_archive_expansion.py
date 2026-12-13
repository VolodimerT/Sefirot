import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from gzip import GzipFile
from importlib.resources import files

import android_bridge
import android_historical_tables as tables

class ArchiveExpansionTest(unittest.TestCase):
    def test_old_league_in_both_user_routes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)/'no-state-writes'
            def call(action, **kw):
                return json.loads(android_bridge.dispatch(root,json.dumps(dict(action=action,**kw))))
            for league in tables.LEAGUES:
                idx=call('match_center_index',scope='archive',season='2017-18',league=league,query='2018')
                self.assertGreater(idx['total'],0)
                card=call('match_center',id=idx['items'][0]['id'])
                self.assertFalse(card['verified'])
                self.assertEqual(card['provenance']['scope'],'ARCHIVE_REPLAY')
                self.assertIsNotNone(card['outcomes'])
                self.assertLess(card['provenance']['cutoff'],card['match']['date'])
                t=call('historical_league',season='2017-18',league=league)
                self.assertEqual(sum(t['outcomes']),t['matches'])
                self.assertFalse(t['live_admission'])
            self.assertFalse(root.exists())

    def test_wrong_archive_pin_is_not_cached(self):
        tables.archive.cache_clear()
        with patch.object(tables,'PIN','0'*64):
            with self.assertRaisesRegex(ValueError,'Контрольная сумма'):
                tables.archive()
        self.assertEqual(tables.archive.cache_info().currsize,0)
        self.assertEqual(len(tables.archive()[2]),45)

    def test_dataset_records_are_not_prospective(self):
        with files('intelligence_history').joinpath('openfootball-ft.jsonl.gz').open('rb') as f, GzipFile(fileobj=f) as g:
            n=0
            for line in g:
                row=json.loads(line)
                self.assertIsNone(row['kickoff_utc'])
                self.assertIs(row['regulation_verified'],False)
                self.assertEqual(row['scope'],'CC0_HISTORICAL_RESEARCH_ONLY')
                n+=1
            self.assertEqual(n,15942)
