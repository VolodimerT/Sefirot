"""Bounded, read-only Android view models. No network, no journal or gate writes."""
from contextlib import closing
from datetime import timedelta
import sqlite3

import genesis_strategic
import team_intelligence
import android_intelligence as lane
import android_openliga as provider
from research.genesis import dashboard, forward as f, openliga_bridge as ol, team_archive
from research.genesis.mind import utc_key


MAX_RECENT=12
MAX_TEAMS=24


def read_db(path):
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
    db.execute('PRAGMA query_only=ON')
    db.execute('PRAGMA trusted_schema=OFF')
    return db


def names_of(raw):
    result={}
    for key in ('team1','team2'):
        record=raw[key]
        name=record.get('teamName')
        if isinstance(name,str) and 0<len(name)<=96 and name.isprintable():
            result[str(record['teamId'])]=name
    return result


def display_match(match,names):
    return dict(match,home_name=names.get(match['home'],'Команда '+match['home']),
                away_name=names.get(match['away'],'Команда '+match['away']))


def calendar(data):
    chosen=provider.config(data)
    if not chosen:
        return dict(status='OPENLIGA_WATCH_DISABLED',consent_enabled=False,fixtures=[])
    current=provider.auto_cached(data) if chosen.get('automatic') is True else chosen
    if current is None:
        return dict(status='NO_ROUND_SNAPSHOT',consent_enabled=True,fixtures=[])
    season,day=current['season'],current['matchday']
    cache=data/'openliga-cache'
    if not ol.paths(cache,season,day)[1].is_file():
        return dict(status='NO_ROUND_SNAPSHOT',consent_enabled=True,season=season,matchday=day,fixtures=[])
    rows,receipt=ol.load_capture(cache,season,day)
    if chosen.get('automatic') and not provider.auto_rows(rows,current,f.clock()):
        return dict(status='NO_ROUND_SNAPSHOT',consent_enabled=True,season=season,matchday=day,fixtures=[])
    observed=f.timestamp(receipt['retrieved_completed_utc'])
    now=f.clock()
    f.check(observed<=now,'Calendar snapshot cannot have a future receipt')
    stale=now-observed>timedelta(hours=12)
    fixtures=[]
    for row in rows.values():
        match=ol.match_identity(row,season)
        goals=lane.regulation(row,observed)
        shape=dict(match=display_match(match,names_of(row)), identity=match,
                   status='FINISHED_SINGLE_SOURCE' if goals is not None else
                   ('UNAVAILABLE' if row['matchIsFinished'] else
                    ('KICKOFF_PASSED' if f.timestamp(match['kickoff'])<=now else 'SCHEDULED')))
        if goals is not None:
            shape['score']=goals
        fixtures.append(shape)
    fixtures.sort(key=lambda x:(f.timestamp(x['match']['kickoff']),x['match']['id']))
    return dict(status='STALE_ROUND' if stale else 'CACHED_ROUND',consent_enabled=True,
                season=season,matchday=day,fixtures=fixtures,
                observed_at=receipt['retrieved_completed_utc'],sha256=receipt['sha256'])


def research(data, fixtures):
    _,path=lane.paths(data)
    if not path.is_file():
        return dict(status='NO_RESEARCH_JOURNAL',recorded=0,stats=None,recent=[])
    want={m['identity']['id']:m['identity'] for m in fixtures}
    with closing(read_db(path)) as db:
        db.execute('BEGIN')
        recorded=db.execute('SELECT count(*) FROM proven').fetchone()[0]
        records=db.execute('''SELECT s.body,a.body,p.body,t.body FROM seals s JOIN accepted a USING(id)
                            JOIN proven p USING(id) LEFT JOIN scores t USING(id)
                            ORDER BY kickoff DESC,s.id DESC LIMIT ?''',(MAX_RECENT,)).fetchall()
        for mid in want:
            got=db.execute('''SELECT s.body,a.body,p.body,t.body FROM seals s JOIN accepted a USING(id)
                            JOIN proven p USING(id) LEFT JOIN scores t USING(id) WHERE s.id=?''',(mid,)).fetchone()
            if got and got not in records:
                records.append(got)
        recent=[]; raws={}
        for seal_raw,wit_raw,proof_raw,score_raw in records:
            seal,_,proof=lane.read_proof(proof_raw,wit_raw,seal_raw)
            proof_key=(seal['source_sha256'],seal['source_observed'])
            if proof_key not in raws:
                row=db.execute('SELECT season,day,raw FROM observations WHERE sha=? AND observed=?',proof_key).fetchone()
                f.check(row is not None and f.sha(row[2])==proof_key[0],'Research observation mismatch')
                raws[proof_key]=(row[0],ol.parse_matches(row[2],row[0],row[1]))
            season,rows=raws[proof_key]
            match=seal['match']
            item=rows[int(match['id'].split(':')[-1])]
            f.check(ol.match_identity(item,season)==match,'Research display identity mismatch')
            score=lane.read_verified(score_raw) if score_raw else None
            if score:
                f.check(score['forecast_digest']==seal['digest'] and score['match_id']==match['id'],
                        'Research score display mismatch')
            summary=dict(match=display_match(match,names_of(item)),identity=match,
                         as_of=seal['as_of'],recorded_at=proof['accepted_durable_before_utc'],
                         source_at=seal['source_observed'],model=seal['model'],probabilities=seal['outcomes'],
                         forecast_digest=seal['digest'],
                         history_rows=seal['history_rows'],score=score,intelligence=seal['intelligence'])
            try:
                summary['strategic']=genesis_strategic.summarize(summary)
            except (ValueError,KeyError,TypeError,AttributeError):
                summary['strategic']=None
            recent.append(summary)
            for fixture in fixtures:
                if fixture['identity']==match:
                    fixture['research']=summary
        return dict(status='RESEARCH_JOURNAL',recorded=recorded,stats=lane.stats(db),recent=recent)


def team_cards(data,names):
    folder,_=lane.paths(data)
    path=folder/'memory.sqlite3'
    if not path.is_file():
        return []
    now=f.clock()
    teams=[]
    with closing(team_archive.open_db(path,read_only=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN')
        matches=db.execute('''SELECT id FROM (SELECT home id FROM genesis_team_archive_match
                            UNION SELECT away id FROM genesis_team_archive_match) ORDER BY id LIMIT ?''',
                           (MAX_TEAMS,)).fetchall()
        for row in matches:
            tid=row[0]
            profile=team_archive.profile(db,tid,now)
            if not profile['overall']['matches']:
                continue
            try:
                dynamic=team_intelligence.archive_profile(db,tid,now)
                form=dynamic['recent']['adjusted']
            except (ValueError,KeyError,TypeError):
                form=None
            teams.append(dict(team_id=tid,name=names.get(tid,'Команда '+tid),
                              contextual_form=form,
                              overall=profile['overall'],home=profile['home'],away=profile['away'],
                              last_five=profile['last_five'],
                              sources=len(profile['sources']),as_of=profile['as_of']))
    return sorted(teams,key=lambda x:(x['name'].casefold(),x['team_id']))


def archive_names(names):
    for _,_,_,raw in reversed(lane.captures(max(lane.PINS),f.clock())):
        for fixture in f.read(b'{"rows":'+raw+b'}')['rows']:
            for tid,name in names_of(fixture).items():
                names.setdefault(tid,name)
    return names


def historical_matches(data,names):
    path=lane.paths(data)[0]/'memory.sqlite3'
    if not path.is_file():
        return []
    now=utc_key(f.clock())
    with closing(read_db(path)) as db:
        rows=db.execute("""SELECT m.id,m.home,m.away,m.kickoff,m.hg,m.ag,r.observed
            FROM genesis_team_archive_match m JOIN genesis_team_archive_receipt r ON m.receipt_sha=r.sha
            WHERE r.available<=? AND m.kickoff<? ORDER BY m.kickoff DESC,m.id LIMIT 10""",(now,now))
        return [dict(match=display_match(dict(id=r[0],home=r[1],away=r[2],kickoff=r[3]),names),
                     score=[r[4],r[5]],observed_at=r[6]) for r in rows]


def view(data,ledger,section):
    f.check(section in ('home','matches','insights','memory','stats'),'Unknown card section')
    try:
        consent=provider.config(data) is not None
    except (ValueError,KeyError,OSError,TypeError,sqlite3.Error):
        consent=False
    try:
        cal=calendar(data)
    except (ValueError,KeyError,OSError,TypeError,sqlite3.Error):
        cal=dict(status='CALENDAR_UNAVAILABLE',consent_enabled=consent,fixtures=[])
    fixtures=cal['fixtures']
    try:
        research_view=research(data,fixtures if section=='matches' else ())
    except (ValueError,KeyError,OSError,TypeError,sqlite3.Error):
        research_view=dict(status='RESEARCH_UNAVAILABLE',recorded=None,stats=None,recent=[])
        for m in fixtures:
            m.pop('research',None)
    verified=None
    try:
        rows=dashboard.local_records(ledger) if section in ('home','stats') else []
        real=[row for row in rows if row['synthetic'] is False]
        scored=[row['score'] for row in real if row['score'] is not None]
        count=len(scored)
        verified=dict(recorded=len(real),scored=count,synthetic=len(rows)-len(real),
                      brier=sum(r['brier_sum_1x2'] for r in scored)/count if count else None,
                      log_loss=sum(r['log_loss'] for r in scored)/count if count else None)
    except (ValueError,KeyError,OSError,TypeError,sqlite3.Error):
        pass
    teams=[]
    archive=[]
    if section=='memory' or (section=='matches' and not fixtures):
        names={}
        for found in [m['match'] for m in research_view['recent']]+[m['match'] for m in fixtures]:
            names.update((found[s],found[s+'_name']) for s in ('home','away')
                         if not found[s+'_name'].startswith('Команда '))
        try:
            # Primary names only from hash-pinned OpenLigaDB snapshots; no network.
            archive_names(names)
            if section=='memory':
                teams=team_cards(data,names)
            else:
                archive=historical_matches(data,names)
        except (ValueError,KeyError,OSError,TypeError,sqlite3.Error):
            teams=None
    # Identity fields are needed only for proof joins, not by the user interface.
    for entry in fixtures+research_view['recent']:
        entry.pop('identity',None)
    return dict(view='GENESIS_RESEARCH_VIEW',section=section,calendar=cal,research=research_view,
                verified=verified,teams=teams,archive=archive,second_source_required=True)
