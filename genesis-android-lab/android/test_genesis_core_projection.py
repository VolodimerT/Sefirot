"""Exercise the same read-only bridge routes the Android activities call."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from android_bridge import dispatch
import android_match_center as cards
from android_genesis_core import explain

class CoreProjectionTest(unittest.TestCase):
    def test_archive_core_is_additive_and_ignores_actual_result(self):
        with TemporaryDirectory() as t:
            root=Path(t)/'no-state'
            idx=cards.archive_index('en.1','2021-22')
            mid=idx['items'][0]['id']
            prior=cards.archived_match(mid)
            full=json.loads(dispatch(root,json.dumps({'action':'match_center','id':mid})))
            core=full.pop('core')
            self.assertEqual(full,prior)
            self.assertEqual(core['status'],'ARCHIVE_CALCULATED')
            self.assertEqual(core['basis'],'ARCHIVE_DATE_PROXY')
            self.assertEqual(core['independent_corroborations'],0)
            self.assertEqual(sum(x['predictive'] for x in core['evidence_groups']),1)
            changed=dict(prior,archived_score=[43,41])
            self.assertEqual(explain(changed),core)
            self.assertFalse(root.exists())

    def test_bridge_passes_allowlisted_evidence_not_target_result(self):
        mid=cards.archive_index('en.1','2021-22')['items'][0]['id']
        previous=cards.archived_match(mid)
        altered=dict(previous,archived_score=[47,48],result={'goals':[47,48]})
        altered['provenance']=dict(altered['provenance'],result_digest='secret')
        altered['strategy']={'evidence_groups':{'BASELINE':['mathematician',{'goals':[47,48]}],
                                                'UNTRUSTED':['[47,48]']},'result_score':[47,48]}
        with TemporaryDirectory() as tmp, patch.object(cards,'archived_match',return_value=altered), \
                patch('android_genesis_core.explain',wraps=explain) as spy:
            got=json.loads(dispatch(tmp,json.dumps({'action':'match_center','id':mid})))
        snapshot=spy.call_args.args[0]
        self.assertEqual(set(snapshot),{'provenance','outcomes','verified','strategy'})
        self.assertEqual(set(snapshot['provenance']),{'scope','source','prediction_status','history_count','cutoff'})
        self.assertEqual(snapshot['strategy'],{'evidence_groups':{'BASELINE':['mathematician']}})
        self.assertNotIn('47, 48',json.dumps(snapshot))
        self.assertEqual(got['archived_score'],[47,48])  # display only
        self.assertEqual(got['core'],explain(previous))

    def test_invalid_types_refused_before_explainer(self):
        prior=cards.archived_match(cards.archive_index('en.1','2021-22')['items'][0]['id'])
        for k,v in (('verified',{'target_result':[33,22]}),('verified',0),('verified',True),
                    ('provenance',{'target_result':[6,7]})):
            with patch.object(cards,'archived_match',return_value=dict(prior,**{k:v})), \
                    patch('android_genesis_core.explain',wraps=explain) as spy:
                with self.assertRaises(ValueError):
                    cards.detail(None,prior['match']['id'])
                spy.assert_not_called()
        for k,v in (('source','3:1'),('history_count',True),('cutoff',{'score':[3,1]}),
                    ('prediction_status',['RETROSPECTIVE']),('scope',{'score':[1,1]})):
            bad=dict(prior,provenance=dict(prior['provenance'],**{k:v}))
            with patch.object(cards,'archived_match',return_value=bad), \
                    patch('android_genesis_core.explain',wraps=explain) as spy:
                with self.assertRaises(ValueError):
                    cards.detail(None,prior['match']['id'])
                spy.assert_not_called()

    def test_unavailable_history_and_nonfinite_outcomes_do_not_imply_confidence(self):
        c=dict(verified=False,outcomes={'HOME':float('nan'),'DRAW':0.2,'AWAY':0.8},
               provenance=dict(scope='LOCAL_RESEARCH',source='OpenLigaDB',prediction_status='FROZEN_RESEARCH'))
        out=explain(c)
        self.assertEqual(out['status'],'ABSTAIN')
        self.assertIsNone(out['leader_gap_pp'])
        self.assertIsNone(out['history_count'])
        self.assertEqual(out['evidence_groups'],[])
        c['verified']=True
        with self.assertRaises(ValueError):
            explain(c)

    def test_live_baseline_shared_lineages_not_votes(self):
        c=dict(verified=False,outcomes={'HOME':0.52,'DRAW':0.24,'AWAY':0.24},
               provenance=dict(scope='LOCAL_RESEARCH',source='OpenLigaDB · ODbL 1.0',prediction_status='FROZEN_RESEARCH',history_count=1),
               strategy={'evidence_groups':{'BASELINE':['mathematician','mathematician','critic'],
                                            'CROSS_CUTTING_DIAGNOSTIC':['critic'],'UNKNOWN':['scout']}})
        out=explain(c)
        self.assertEqual(out['status'],'SEALED_RESEARCH')
        self.assertEqual(out['leader_gap_pp'],28)
        self.assertEqual([g['count'] for g in out['evidence_groups']],[1,1])
        self.assertFalse(out['model_changed'])
        with TemporaryDirectory() as t, patch('android_live_match_center.live_detail',return_value=c):
            full=cards.detail(Path(t),'oldb:bl1:2026:1')
        self.assertEqual(full['outcomes'],c['outcomes'])
        self.assertFalse(full['verified'])

    def test_quality_denominators_separate_and_fail_closed(self):
        with TemporaryDirectory() as tmp:
            a=json.loads(dispatch(tmp,'{"action":"quality_center"}'))
            self.assertEqual(a['archive_catalog'],dict(matches=15942,leagues=5,seasons=9))
            self.assertEqual(a['archive']['n'],1681)
            with patch('android_history_catalog.snapshot',side_effect=ValueError):
                b=json.loads(dispatch(tmp,'{"action":"quality_center"}'))
            self.assertIsNone(b.pop('archive_catalog'))
            a.pop('archive_catalog')
            self.assertEqual(a,b)
