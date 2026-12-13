"""Host tests against the exact Python code packaged by Android. No real records."""
from pathlib import Path
import sys, json, tempfile, sqlite3, datetime, copy
from unittest.mock import patch
root=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/'android/app/src/main/python'))
import android_bridge as b
from research.genesis import forward as f
from research.genesis.run import run
from sefirot.identity import model_code_hash
D=json.loads((root/'demo-synthetic-sports.json').read_text())

def req(path, action, **kwargs):
    return json.loads(b.dispatch(str(path),json.dumps(dict(action=action,**kwargs))))
def reject(fn):
    try: fn()
    except (ValueError,KeyError): return
    raise AssertionError('expected refusal')
def js(x): return json.dumps(x)

def run_tests():
    with tempfile.TemporaryDirectory() as path:
        assert req(path,'journal')['local']==[]
        for mode in ('STANDARD','ADVANCED','EXPERT','GENESIS'):
            got=req(path,'run',sports=js(D),mode=mode)
            assert got==run(D,mode=mode) and got['synthetic'] is True
            assert got['status']=='PROVISIONAL' and got['r0']['model_code_hash']==model_code_hash(root/'src/sefirot')
        assert req(path,'journal')['local']==[]
        print('PASS four modes; exact model identity and no implicit seal')
        reject(lambda:req(path,'bogus'))
        reject(lambda:req(path,'run',sports=js(D),mode='STANDARD',ignored='x'*750000))
        reject(lambda:req(path,'queue',sports=js(D),schedule='{}'))
        reject(lambda:req(path,'seal',sports=js(D),schedule='{}'))
        print('PASS input cap, synthetic queue rejection, late seal rejection')
        now=datetime.datetime(2000,1,1,13,tzinfo=datetime.timezone.utc)
        prov=lambda url,at,**extra:dict(url=url,observed_at=at,sha256='a'*64,**extra)
        schedule={'synthetic':True,'match':D['match'],'provider':prov('https://test.invalid/a',D['as_of']), 'dfl':prov('https://test.invalid/b',D['as_of'])}
        with patch.object(f,'clock',return_value=now):
            seal=req(path,'seal',sports=js(D),schedule=js(schedule))
            assert seal['status']=='SEALED'
            reject(lambda:req(path,'seal',sports=js(D),schedule=js(schedule)))
        print('PASS synthetic pre-match seal; duplicate blocked')
        ft={'synthetic':True,'match':D['match'],'status':'FINAL_REGULATION_90','provider':prov('https://test.invalid/a','2000-01-02T14:00:00Z',score=[2,1]),'dfl':prov('https://test.invalid/b','2000-01-02T14:00:00Z',score=[2,1])}
        with patch.object(f,'clock',return_value=datetime.datetime(2000,1,2,15,tzinfo=datetime.timezone.utc)):
            wrong=copy.deepcopy(ft);wrong['dfl']['score']=[1,1]
            reject(lambda:req(path,'score',ft=js(wrong)))
            assert req(path,'score',ft=js(ft))['outcome']=='HOME'
            rows=req(path,'journal')['local'];assert len(rows)==1 and rows[0]['score']['regulation_score']==[2,1]
        print('PASS FT conflict gate, settlement and journal replay')
        exported=b.backup(path)
        with sqlite3.connect(exported) as db:
            assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
            assert db.execute('SELECT COUNT(*) FROM records').fetchone()==(2,)
        # Reopen the exact exported data in a clean app directory (host recovery only).
        with tempfile.TemporaryDirectory() as fresh:
            import shutil
            _, ledger, _=b.state(fresh);shutil.copyfile(exported,ledger)
            assert req(fresh,'journal')['local']==req(path,'journal')['local']
        print('PASS nonempty SQLite export and host recovery')
        assert req(path,'poll')['status']=='NO_JOBS'
        assert req(path,'journal')['worker']['status']=='NO_JOBS'
        print('PASS bounded poll receipt and durable status')
    # The real-shaped fixture below is fabricated for a temporary integration test only.
    # It checks the namespace gate and inbox flow, not real data/source rights.
    with tempfile.TemporaryDirectory() as path:
        s=copy.deepcopy(D);s['synthetic']=False
        s['match'].update(id='oldb:bl1:2000:123',home='1',away='2',league='bl1')
        s['history'][0].update(home='1',away='2',league='bl1')
        schedule={'synthetic':False,'match':s['match'],'provider':prov('https://api.openligadb.de/getmatchdata/bl1/2000',s['as_of']), 'dfl':prov('https://www.bundesliga.com/test',s['as_of'])}
        with patch.object(f,'clock',return_value=now):
            assert req(path,'queue',sports=js(s),schedule=js(schedule))['status']=='QUEUED'
            assert req(path,'queue',sports=js(s),schedule=js(schedule))['status']=='QUEUED'
            altered=copy.deepcopy(s);altered['history'][0]['home_goals']=3
            reject(lambda:req(path,'queue',sports=js(altered),schedule=js(schedule)))
            result=req(path,'poll');assert result['outcomes']=={'SEALED':1},result
            assert req(path,'poll')['outcomes']=={'AWAITING_FT':1}
        ft={'synthetic':False,'match':s['match'],'status':'FINAL_REGULATION_90','provider':prov('https://api.openligadb.de/getmatchdata/bl1/2000','2000-01-02T14:00:00Z',score=[2,1]),'dfl':prov('https://www.bundesliga.com/test','2000-01-02T14:00:00Z',score=[2,1])}
        with patch.object(f,'clock',return_value=datetime.datetime(2000,1,2,15,tzinfo=datetime.timezone.utc)):
            wrong=copy.deepcopy(ft);wrong['dfl']['score']=[1,1]
            reject(lambda:req(path,'queue_ft',ft=js(wrong)))
            assert req(path,'queue_ft',ft=js(ft))['status']=='FT_QUEUED'
            assert req(path,'poll')['outcomes']=={'SCORED':1}
            assert req(path,'poll')['outcomes']=={'ALREADY_SCORED':1}
        print('PASS isolated fabricated inbox lifecycle, immutable input and idempotent poll')
if __name__=='__main__':run_tests()
