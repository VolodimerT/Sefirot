"""Archived real pre-match fixture, simulated FT; no live provider requests."""
from contextlib import closing
from datetime import timedelta
import json
import sqlite3
import tempfile
from unittest import TestCase, main
from unittest.mock import patch

import android_bridge as bridge
import android_intelligence as research
import android_openliga as provider
from research.genesis import forward as f, openliga_bridge as ol
from test_intelligence_research import CAPTURE, install_snapshot

OBS=f.timestamp('2026-12-13T11:18:09.600357Z')
LATER=f.timestamp('2026-12-14T07:00:00Z')
SEASON=2026
BASE=CAPTURE.read_bytes()


def seed(root):
    data,ledger,_=bridge.state(root)
    old=install_snapshot(data,BASE,OBS)
    research.advance(data,old,clock=lambda:OBS+timedelta(seconds=2))
    provider.watch_automatic(data)
    return data,ledger


def mock_old(bad=None):
    rows=json.loads(BASE)
    for row in rows:
        if row['matchID'] in (83267,83266):
            row.update(matchIsFinished=True,matchResults=[dict(resultTypeKind='After90Minutes',
                                                               pointsTeam1=0,pointsTeam2=0)])
        if bad=='group':
            row['group']['groupID']+=1
        if bad=='kickoff' and row['matchID']==83267:
            row['matchDateTimeUTC']='2026-12-13T14:35:00Z'
    return json.dumps(rows).encode()


def tick(root, now, calls, *, bad=None, response=None):
    old=mock_old(bad)
    row=json.loads(BASE)[0]
    row.update(matchID=990001,matchDateTimeUTC='2026-12-18T19:30:00Z',
               matchIsFinished=False,matchResults=[])
    row['group'].update(groupID=11111,groupOrderID=14)
    current=json.dumps([row]).encode()
    def wire(url,etag):
        calls.append(url)
        if url==provider.CURRENT_GROUP:
            return 200,{},b'{"groupID":11111,"groupOrderID":14}'
        if 'getlastchangedate' in url:
            return 200,{},json.dumps(f.z(now)).encode()
        if url.endswith('/14'):
            return 200,{},current
        if url.endswith('/13'):
            if response is not None:
                return response
            return 200,{},old
        raise AssertionError(url)
    real=provider.sync
    original_adv=research.advance
    with patch.object(f,'clock',return_value=now),patch.object(provider,'randbelow',return_value=0), \
         patch.object(provider,'sync',side_effect=lambda d:real(d,transport=wire)), \
         patch.object(research,'advance',side_effect=lambda d,o:original_adv(d,o,clock=lambda:now)):
        return json.loads(bridge.dispatch(root,'{"action":"provider_sync"}'))


class Rollover(TestCase):
    def test_least_recent_slot_rotates_older_rounds(self):
        from android_late_ft import choose,mark_selected
        with tempfile.TemporaryDirectory() as root:
            data,_,_=bridge.state(root)
            rounds={(2026,12):{},(2026,13):{}}
            self.assertEqual(choose(data,rounds,LATER),(2026,12))
            mark_selected(data,(2026,12),LATER)
            self.assertEqual(choose(data,rounds,LATER+timedelta(hours=12)),(2026,13))

    def test_one_window_only_older_ft_then_current_and_no_second_write(self):
        with tempfile.TemporaryDirectory() as root:
            data,ledger=seed(root)
            with closing(sqlite3.connect(research.paths(data)[1])) as db:
                before=db.execute('SELECT count(*) FROM seals').fetchone()
            calls=[]
            got=tick(root,LATER,calls)
            self.assertEqual(got['status'],'SETTLEMENT_REFRESHED')
            self.assertEqual(got['matchday'],14)
            self.assertEqual(got['settlement_round']['matchday'],13)
            self.assertEqual(got['research']['new_scores'],2)
            self.assertEqual(calls,[provider.CURRENT_GROUP,ol.url(SEASON,13).replace('getmatchdata','getlastchangedate'),
                                    ol.url(SEASON,13)])
            with closing(sqlite3.connect(research.paths(data)[1])) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM seals').fetchone(),before)
                scores=[research.read_verified(raw) for raw, in db.execute('SELECT body FROM scores ORDER BY id')]
                self.assertEqual([r['match_id'] for r in scores],['oldb:bl1:2026:83266','oldb:bl1:2026:83267'])
                self.assertTrue(all(r['status']=='RESEARCH_FT_UNCORROBORATED' for r in scores))
            calls.clear()
            early=tick(root,LATER+timedelta(minutes=5),calls)
            self.assertEqual(early['status'],'WAIT_COOLDOWN')
            self.assertEqual(calls,[])
            self.assertEqual(early['research'].get('new_scores',0),0)
            calls.clear()
            current=tick(root,LATER+timedelta(hours=7),calls)
            self.assertEqual(current['status'],'CAPTURED')
            self.assertEqual(current['matchday'],14)
            self.assertEqual(calls,[provider.CURRENT_GROUP,ol.url(SEASON,14).replace('getmatchdata','getlastchangedate'),
                                    ol.url(SEASON,14)])
            self.assertFalse(ledger.exists())

    def test_identity_mismatch_and_old_round_does_not_starve_current(self):
        with tempfile.TemporaryDirectory() as root:
            data,ledger=seed(root)
            calls=[]
            got=tick(root,LATER,calls,bad='kickoff')
            self.assertEqual(got['research']['late_scores'],1)
            self.assertFalse(ledger.exists())
            self.assertEqual(research.status(data)['research_stats']['scored'],1)
            calls.clear()
            current=tick(root,LATER+timedelta(hours=7),calls)
            self.assertEqual(current['status'],'CAPTURED')  # outstanding failed old identity does not starve current
            self.assertTrue(all('/13' not in call for call in calls))
            with closing(sqlite3.connect(research.paths(data)[1])) as db:
                self.assertEqual(db.execute('SELECT id FROM scores').fetchall(),[('oldb:bl1:2026:83266',)])

    def test_persisted_server_floor_from_previous_round_is_global(self):
        with tempfile.TemporaryDirectory() as root:
            data,_=seed(root)
            calls=[]
            got=tick(root,LATER,calls,response=(429,{'Retry-After':'172800'},None))
            self.assertEqual(got['status'],'WAIT_HTTP')
            self.assertEqual(got['http_status'],429)
            self.assertEqual(got['next_attempt_utc'],f.z(LATER+timedelta(days=2)))
            calls.clear()
            repeat=tick(root,LATER+timedelta(hours=25),calls)
            self.assertEqual(repeat['status'],'WAIT_COOLDOWN')
            self.assertEqual(repeat['next_attempt_utc'],got['next_attempt_utc'])
            self.assertEqual(calls,[])

    def test_recover_valid_old_cache_after_interruption_without_network(self):
        with tempfile.TemporaryDirectory() as root:
            data,ledger=seed(root)
            install_snapshot(data,mock_old(),LATER)
            def offline(*args):
                raise AssertionError('network inside existing cooldown')
            with patch.object(f,'clock',return_value=LATER+timedelta(minutes=1)):
                group=b'{"groupID":11111,"groupOrderID":14}'
                auto=dict(provider.auto_selection(group,LATER),body=group.decode())
                ol.save(data/provider.AUTO_SELECTION,ol.json_bytes(auto))
                ol.save(data/'openliga-rate.json',ol.json_bytes(dict(failures=0,round_route='settlement',
                    next_attempt_utc=f.z(LATER+timedelta(hours=6)),reason=provider.RESERVED)))
                real=provider.sync
                with patch.object(provider,'sync',side_effect=lambda d:real(d,transport=offline)):
                    got=json.loads(bridge.dispatch(root,'{"action":"provider_sync"}'))
                    self.assertEqual(got['status'],'WAIT_COOLDOWN')
                    self.assertEqual(got['research']['late_scores'],2)
                    provider.stop(data)
                    stopped=json.loads(bridge.dispatch(root,'{"action":"provider_sync"}'))
                    self.assertEqual(stopped['status'],'OPENLIGA_WATCH_DISABLED')
                    self.assertNotIn('late_scores',stopped['research'])
            self.assertFalse(ledger.exists())

    def test_wrong_original_round_group_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            data,ledger=seed(root)
            calls=[]
            got=tick(root,LATER,calls,bad='group')
            self.assertNotEqual(got['status'],'SETTLEMENT_REFRESHED')
            self.assertEqual(research.status(data)['research_stats']['scored'],0)
            self.assertFalse(ledger.exists())


if __name__=='__main__':
    main()
