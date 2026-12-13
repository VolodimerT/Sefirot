import json
from pathlib import Path
from tempfile import TemporaryDirectory
import android_bridge
with TemporaryDirectory() as p:
 r=json.loads(android_bridge.dispatch(p,'{"action":"history_catalog"}'))
 assert r['status']=='HISTORICAL_CATALOG' and len(r['sources'])==45
 assert r['historical_ft']==sum(s['historical_ft'] for s in r['sources'])==15942
 assert r['fixtures_only']==10 and r["quarantined"]==260
 assert not r['live_forecast_admitted'] and not r['independent_source'] and not r['first_publication_known']
 assert list(Path(p).iterdir())==[]
 print('PASS exact 45 approved historical snapshots, no app state or model writes')
