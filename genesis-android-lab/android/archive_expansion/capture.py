"""Single-purpose, pinned public CC0 historical capture; no shared/live application writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.request import Request, build_opener, HTTPRedirectHandler

UPSTREAM='https://raw.githubusercontent.com/openfootball/football.json/'
PIN='3b8066e9c5825a84536185b8f11482cee3c7cb97'
SEASONS=('2023-24','2024-25','2025-26')
LEAGUES={'en.1':'England Premier League', 'de.1':'Germany Bundesliga',
         'es.1':'Spain Primera Division','it.1':'Italy Serie A','fr.1':'France Ligue 1'}
FILES=['README.md']+[s+'/'+l+'.json' for s in SEASONS for l in LEAGUES]
MAX_BYTES = 500_000
LOCAL_SHA = Path(__file__).with_name("SOURCE_SHA256.json")

def z():
    return datetime.now(timezone.utc).isoformat().replace('+00:00','Z')

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError('Refusing unplanned redirect')

def grab(root, rel, commit):
    url=UPSTREAM+commit+'/'+rel
    started=z()
    with build_opener(NoRedirect()).open(Request(url, headers={
        'User-Agent':'SEFIROT-GENESIS-HISTORICAL-RESEARCH/1.0',
        'Accept-Encoding':'identity',
    }), timeout=22) as resp:
        if resp.status != 200 or resp.geturl()!=url:
            raise ValueError(f'invalid source response: {rel}')
        raw=resp.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES or not raw:
            raise ValueError(f'invalid source size: {rel}')
        completed=z()
        receipt=dict(path=rel,url=url,http_status=resp.status,started_at_utc=started,
                     observed_at_utc=completed,size_bytes=len(raw),sha256=sha256(raw).hexdigest(),
                     etag=resp.headers.get('ETag'))
    if receipt['sha256'] != json.loads(LOCAL_SHA.read_text())[rel]:
        raise ValueError(f'Pinned source bytes changed: {rel}')
    if rel.endswith('.json'):
        obj=json.loads(raw)
        if not isinstance(obj,dict) or not isinstance(obj.get('matches'),list):
            raise ValueError(f'bad league file: {rel}')
    elif 'dedicated to the public domain' not in raw.decode('utf-8'):
        raise ValueError('No CC0/public-domain project declaration in pinned README')
    path=root/rel
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb') as file:
        file.write(raw)
    return receipt

def run(dest, commit=PIN):
    if commit!=PIN or not re.fullmatch('[0-9a-f]{40}',commit):
        raise ValueError('Exact permitted source commit required')
    dest.mkdir(parents=True,exist_ok=False)
    declaration=grab(dest,'README.md',commit)
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows=list(pool.map(lambda name:grab(dest,name,commit),FILES[1:]))
    receipt=dict(repository='openfootball/football.json',commit=commit,
                 scope='HISTORICAL_RESEARCH',license='CC0-1.0',receipt_semantics='ACTUAL_DOWNLOAD_NOT_MATCH_FIRST_PUBLICATION',
                 sources=[declaration]+rows)
    (dest/'CAPTURE.json').write_text(json.dumps(receipt, indent=2)+'\n',encoding='utf-8')
    return len(rows)

if __name__=='__main__':
    arg=argparse.ArgumentParser()
    arg.add_argument('directory',type=Path)
    ns=arg.parse_args()
    print(f'Captured {run(ns.directory)} pinned season files and project license/readme')
