import unittest
from research.football_intelligence_v7.stage_i import (
    IDENTITY, example, original, scenario, synthetic_sports, validate)
from sefirot.contracts import Policy
from sefirot.goal_model import estimate


class StageITest(unittest.TestCase):
    cutoff = '2000-01-01T12:03:00Z'

    def check(self, patch, reason, raw=None):
        result, = validate([(dict(example(), **patch), original() if raw is None else raw)], self.cutoff)
        self.assertFalse(result['accepted'])
        self.assertIn(reason, result['reasons'])
        self.assertEqual(result['claims'], [dict(status='UNKNOWN', field='ht_score', value=None)])

    def test_identity_and_rights(self):
        for field in (*IDENTITY, 'source', 'rights'):
            with self.subTest(field=field):
                self.check({field: 'other'}, 'INVALID_'+field.upper())

    def test_chronology(self):
        for field in ('received', 'published', 'verified'):
            for value in (None, 'unspecified', '2000-01-01T12:00:00'):
                self.check({field: value}, 'UNKNOWN_'+field.upper())
            self.check({field: '2000-01-02T00:00:00Z'}, 'FUTURE_LEAKAGE')
        self.check({'verified': '2000-01-01T12:00:00Z'}, 'CHRONOLOGY')
        self.check({'published': '2000-01-01T11:59:59Z'}, 'PUBLICATION_MISMATCH')

    def test_freshness_boundary(self):
        batch = [(example(), original())]
        self.assertTrue(validate(batch,'2000-01-01T12:15:00Z')[0]['accepted'])
        self.assertIn('STALE',validate(batch,'2000-01-01T12:15:01Z')[0]['reasons'])

    def test_originals_and_dedup(self):
        self.check({'sha256': '0'*64}, 'HASH_MISMATCH')
        self.check({}, 'UNREGISTERED_ORIGINAL', raw=b'other')
        record = example()
        batch = [(record,None),(record,original()),(dict(record),original())]
        missing, valid, duplicate = validate(batch,self.cutoff)
        self.assertIn('MISSING_ORIGINAL',missing['reasons'])
        self.assertEqual(valid['claims'],[dict(status='FACT',field='ht_score',value=[0,0]),
                                         dict(status='INFERENCE',field='scoreless_at_ht',value=True)])
        self.assertEqual(valid['age_seconds'],180)
        self.assertEqual(duplicate['reasons'],['DUPLICATE'])
        incomplete, = validate([({},None)],self.cutoff)
        self.assertEqual(set(incomplete['metadata_coverage']['missing']),set(record))

    def test_s1_parity(self):
        mass, _, summary = estimate(synthetic_sports(),Policy())
        output = scenario('S1')
        self.assertEqual(mass,{(h,a):p for h,a,p in output['scores']})
        self.assertEqual(output['rates'],summary['rates'])
        self.assertAlmostEqual(sum(output['outcomes']),1)
        self.assertAlmostEqual(output['outcomes'][1],sum(p for (h,a),p in mass.items() if h==a))

    def test_future_scenarios_closed(self):
        self.assertIsNone(scenario('S2')['probabilities'])
        with self.assertRaisesRegex(ValueError,'UNSUPPORTED_SCENARIO'):
            scenario('EARLY_GOAL')

    def test_canonical_fields_and_conflicts(self):
        from research.football_intelligence_v7.stage_i import ALIASES, canonical_example
        expected = canonical_example(self.cutoff)

        def verify(record):
            return validate([(record,original())],self.cutoff)[0]

        self.assertEqual(verify(expected)['evidence'],expected)
        self.assertEqual(verify(example())['evidence'],expected)
        for key in expected:
            with self.subTest(key=key):
                self.assertIn('INVALID_CANONICAL_'+key.upper(),
                              verify(dict(expected,**{key:'unregistered'}))['reasons'])
                self.assertFalse(verify({k:v for k,v in expected.items() if k!=key})['accepted'])
        for key, alias in ALIASES.items():
            with self.subTest(alias=alias):
                self.assertIn('ALIAS_CONFLICT_'+key.upper(),
                              verify(dict(expected,**{alias:'conflict'}))['reasons'])
        rows = validate([(example(),original()),(expected,original())],self.cutoff)
        self.assertEqual(rows[1]['reasons'],['DUPLICATE'])

    def test_s1_js_core_and_python_aggregates(self):
        import json
        from pathlib import Path
        import subprocess
        from sefirot.markets import market_from_key, probabilities
        output = scenario('S1')
        mass, _, _ = estimate(synthetic_sports(),Policy())
        rates = output['rates']
        script = """import core from './december-quest-site/autonomous/core.js';
                    console.log(JSON.stringify(core.outcomes(...process.argv.slice(1).map(Number))))"""
        root = Path(__file__).resolve().parents[1]
        js = json.loads(subprocess.check_output(['node','--input-type=module','-e',script,
                        str(rates['home']),str(rates['away'])],cwd=root))
        markets = output['markets']
        for i,key in enumerate(('home','draw','away')):
            self.assertAlmostEqual(markets['1X2'][i],js[key],delta=0.0000051)
        for line,pair in markets['TOTAL'].items():
            js_over = js['o'+line.replace('.','')]
            for side,value in pair.items():
                win,*_ = probabilities(market_from_key('TOTAL:'+side.upper()+':'+line),mass)
                self.assertAlmostEqual(value,win,places=12)
                self.assertAlmostEqual(value,js_over if side=='over' else 1-js_over,delta=0.0000051)
