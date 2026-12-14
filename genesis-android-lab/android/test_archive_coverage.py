from datetime import date,timedelta
from unittest import TestCase
from unittest.mock import patch
from android_historical_tables import archive
from android_archive_coverage import coverage
from android_match_center import calculation,archived_match

class CoverageTest(TestCase):
    def test_missing_team_no_prior_prediction(self):
        _,_,g=archive(); day=date(2026,12,12)
        r=[x for (l,s),rr in g.items() if l=='en.1' for x in rr if day-timedelta(days=730)<=date.fromisoformat(x[0])<=day]
        with self.assertRaisesRegex(ValueError,'Недостаточно'):calculation(r,day,'missing',r[-1][2])
    def test_empty_and_same_team_rejected(self):
        with self.assertRaises(ValueError):calculation([],date(2026,12,12),'a','b')
        with self.assertRaises(ValueError):calculation([],date(2026,12,12),'a','a')
    def test_future_old_duplicate_rejected(self):
        _,_,g=archive();r=g['en.1','2025-26'][-1]; day=date.fromisoformat(r[0])
        for rr,cut in [([r],day-timedelta(days=1)),([r],day+timedelta(days=731)),([r,r],day)]:
            with self.assertRaisesRegex(ValueError,'Дубли'):calculation(rr,cut,r[2],r[4])
    def test_real_archived_match_unchanged_path(self):
        _,_,g=archive();r=g['en.1','2025-26'][-1];x=archived_match(r[1]);self.assertAlmostEqual(sum(x['outcomes'].values()),1);self.assertFalse(x['verified'])
    def test_missing_team_and_suggestions(self):
        x=coverage('en.1',date(2026,12,12),'Hull City','Tottenham')
        self.assertEqual(x['home']['suggestions'],[]);self.assertEqual(x['away']['status'],'UNRESOLVED_ID');self.assertEqual(len(x['away']['suggestions']),2);self.assertFalse(x['forecast_created'])
    def test_stale_even_if_exact(self):
        x=coverage('it.1',date(2026,12,12),'Juventus FC','AC Monza')
        self.assertEqual(x['away']['last_match'],'2025-05-18');self.assertIn('STALE_HISTORY',x['flags']);self.assertFalse(x['live_admission']);self.assertFalse(x['verified'])
    def test_future_rows_excluded(self):
        x=coverage('it.1',date(2017,1,1),'Juventus FC','AC Monza');self.assertIsNone(x['latest_league_match']);self.assertEqual(x['away']['suggestions'],[])
    def test_no_implicit_alias_merge(self):
        x=coverage('es.1',date(2026,12,12),'Espanyol','RC Celta de Vigo')
        self.assertEqual(x['home']['status'],'UNRESOLVED_ID');self.assertEqual(len(x['home']['suggestions']),2)
    def test_same_team_flag(self):
        x=coverage('it.1',date(2026,12,12),'Genoa CFC','Genoa CFC');self.assertIn('SAME_TEAM',x['flags'])

    def test_integration_through_phone_dispatch(self):
        import json
        from android_bridge import dispatch
        from tempfile import TemporaryDirectory
        _,_,groups=archive()
        target=groups['en.1','2025-26'][-1]
        with TemporaryDirectory() as root:
            x=json.loads(dispatch(root,json.dumps(dict(action='match_center',id=target[1]))))
        cov=x['archive_coverage']
        self.assertEqual(cov['scope'],'ARCHIVE_COVERAGE_AUDIT')
        self.assertEqual(cov['cutoff'],x['provenance']['cutoff'])
        for side,idx in [('home',2),('away',4)]:
            self.assertEqual(cov[side]['team_id'],target[idx])
            self.assertEqual(cov[side]['window_matches'],x['archive_context'][side]['total'][0])
            self.assertLess(cov[side]['last_match'],target[0])
        self.assertFalse(cov['live_admission'])
        self.assertFalse(x['verified'])
        self.assertAlmostEqual(sum(x['outcomes'].values()),1)

    def test_exact_id_precedence_and_no_name_fallback(self):
        rows=(('2020-01-01','m','exact','One','other','exact',2,1),)
        with patch('android_archive_coverage.archive',return_value=(None,None,{('en.1',s): rows if i==0 else () for i,s in enumerate(__import__('android_archive_coverage').SEASONS)})):
            got=coverage('en.1',date(2020,1,2),'exact','One',exact_ids=True)
        self.assertEqual(got['home']['team_id'],'exact')
        self.assertEqual(got['away']['status'],'UNRESOLVED_ID')

    def test_rekeyed_duplicate_and_self_match_fail_closed(self):
        day=date(2025,6,1)
        repeated=[('2025-05-01',str(i),'a','A','b','B',1,0) for i in range(8)]
        with self.assertRaisesRegex(ValueError,'Дубли'):
            calculation(repeated,day,'a','b')
        with self.assertRaisesRegex(ValueError,'Дубли'):
            calculation([('2025-05-01','m','a','A','a','A',1,0)],day,'a','b')

    def test_swapped_sides_cannot_turn_seven_matches_into_eight(self):
        import json
        from android_bridge import dispatch
        from tempfile import TemporaryDirectory
        _,_,real=archive()
        league,season='en.1','2025-26'
        catalog,meta,_=archive()
        target=real[league,season][-1]
        day,mid,home,hn,away,an,_,_=target
        day=date.fromisoformat(day)
        prior=[]
        for i in range(7):
            d=(day-timedelta(days=3+i)).isoformat()
            prior.append((d,f'prior-{i}',home,hn,away,an,2,0))
        d,_,h,hname,a,aname,hg,ag=prior[0]
        twin=(d,'adversarial-duplicate',a,aname,h,hname,ag,hg)
        groups={key:() for key in real}
        groups[league,season]=tuple(prior+[target])
        with TemporaryDirectory() as root, patch('android_match_center.archive',return_value=(catalog,meta,groups)), patch('android_archive_coverage.archive',return_value=(catalog,meta,groups)):
            request=json.dumps(dict(action='match_center',id=mid))
            before=json.loads(dispatch(root,request))
            self.assertIsNone(before['outcomes'])
            self.assertEqual(before['provenance']['prediction_status'],'ABSTAIN')
            groups[league,season]=tuple(prior+[twin,target])
            with self.assertRaisesRegex(ValueError,'Дубли'):
                dispatch(root,request)
            # A return fixture on a different date is allowed.
            genuine=((day-timedelta(days=10)).isoformat(),*twin[1:])
            groups[league,season]=tuple(prior+[genuine,target])
            valid=json.loads(dispatch(root,request))
            self.assertEqual(valid['provenance']['prediction_status'],'RETROSPECTIVE')
            self.assertAlmostEqual(sum(valid['outcomes'].values()),1)
            self.assertFalse(valid['verified'])
