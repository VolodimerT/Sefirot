import json
import unittest

from research.football_intelligence_v7 import wyscout_lab as lab


class WyscoutLabTests(unittest.TestCase):
    def setUp(self):
        self.raw = lab.fixture_bytes()
        self.meta = lab.receipt()
        self.match = json.loads(self.raw['match'])
        self.events = json.loads(self.raw['events'])

    def test_receipt_scope_and_availability(self):
        for key in ('purpose','source','revision','match','competition','home','away','market',
                    'published','verified','received','hashes'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.historical_bundle(self.raw,dict(self.meta,**{key:None}),lab.VERIFIED)
        for cutoff in (lab.RECEIVED,'unknown'):
            with self.assertRaises(ValueError):
                lab.historical_bundle(self.raw,self.meta,cutoff)
        with self.assertRaises(ValueError):
            lab.historical_bundle(self.raw,self.meta,lab.VERIFIED,purpose='TRAIN')
        for raw in ({},dict(self.raw,events=self.raw['events']+b' ')):
            with self.assertRaises(ValueError):
                lab.historical_bundle(raw,self.meta,lab.VERIFIED)

    def test_reconstruction_vector_and_clock(self):
        out = lab.historical_bundle(self.raw,self.meta,lab.VERIFIED)
        self.assertEqual((out['ht'],out['ft'],out['duplicates']),([1,0],[1,2],1))
        self.assertEqual([r['score_before'] for r in out['events']],[[0,0],[0,0],[1,0],[1,1]])
        self.assertEqual([r['minute'] for r in out['events']],[1,46,46,47])
        self.assertIsNone(out['events'][2]['positions'])
        self.assertEqual(out['events'][0]['positions'][1],dict(x=55,y=50))
        team = dict(out['match_vector'][str(lab.HOME)])
        features = team.pop('features')
        for name, ids in dict(observed_events=[1,3,5],passes=[1,5],shots_event10=[3],located_events=[1,3]).items():
            feature = features[name]
            self.assertEqual(feature['event_ids'],ids)
            self.assertEqual(feature['sample_n'],3)
            self.assertEqual(feature['value'],len(ids))
            self.assertEqual(feature['source_hash'],self.meta['hashes']['events'])
            self.assertEqual(feature['completeness']['known'],2 if name=='located_events' else 3)
        self.assertEqual(team,
                         dict(observed_events=3,passes=2,shots_event10=1,located_events=2,
                              evidence_ids=[1,3,5]))
        self.assertEqual(out['substitutions'][0]['minute'],64)
        self.assertEqual(out['substitutions'][0]['player_in'],7002)
        self.assertEqual(lab._normalize(self.match,list(reversed(self.events)))['events'],out['events'])

    def test_bad_event_rows(self):
        for patch in (dict(matchId=1),dict(teamId=2),dict(matchPeriod='P'),dict(eventSec=-1),
                      dict(positions=[dict(x=101,y=55)]),dict(tags=[dict(id=101),dict(id=102)])):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                lab._normalize(self.match,[dict(self.events[0],**patch),*self.events[1:]])
        for extra in (dict(self.events[0],eventSec=52),dict(self.events[1],id=40)):
            with self.assertRaises(ValueError):
                lab._normalize(self.match,self.events+[extra])

    def test_missing_goals_and_substitutions(self):
        with self.assertRaisesRegex(ValueError,'SCORE_RECONCILIATION'):
            lab._normalize(self.match,self.events[:-1])
        data = self.match['teamsData'][str(lab.HOME)]['formation']
        data.pop('substitutions')
        self.assertEqual(lab._normalize(self.match,self.events)['substitutions'][0]['status'],'UNKNOWN')
