"""Reproduce the bundled historical-only archive from already available pinned Git objects."""
import argparse
from collections import Counter
from gzip import compress, decompress
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from intake import admit, load, near_signature

HERE = Path(__file__).resolve().parent
BASE_RAW = '547de3393f05c679bc96802f366ea91b76fa86ebfbe77a7184b336b650bf4d40'
BASE_SUMMARY = '8e2c1d0dfffb7a121c475339f707e825ab0b17509f8c2b6309b691f0ad87b63e'

def require(value, reason):
    if not value:
        raise ValueError(reason)

def sha(data):
    return sha256(data).hexdigest()

def stable(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()

def build(repo, base, output):
    lock = load((HERE/'input-lock.json').read_bytes())
    commit = lock['source_commit']
    def blob(path):
        return subprocess.check_output(['git', '-C', str(repo), 'show', f'{commit}:{path}'])
    readme = blob('README.md')
    require(b'dedicated to the public domain' in readme, 'missing source declaration')
    old = decompress((base/'openfootball-ft.jsonl.gz').read_bytes())
    old_summary = (base/'openfootball-archive-summary.json').read_bytes()
    require(sha(old) == BASE_RAW and sha(old_summary) == BASE_SUMMARY, 'wrong baseline pack')
    catalog = load(old_summary)
    require(commit == catalog['source_commit'], 'different OpenFootball revision')
    inputs = []
    for item in lock['sources']:
        path = f"{item['season']}/{item['league']}.json"
        raw = blob(path)
        require(0 < len(raw) <= 500_000 and sha(raw) == item['sha256'], f'drift: {path}')
        inputs.append((dict(path=path, sha256=item['sha256'],
                            observed_at_utc=item['observed_at_utc']), load(raw)))
    require(len({rec['path'] for rec, _ in inputs}) == len(inputs) == 30, 'wrong archive scope')
    added, fixtures, rejected, _ = admit(inputs)
    delta = Counter((row['league'], row['season']) for row in added)
    require(all(delta[item['league'], item['season']] == item['historical_ft']
                for item in lock['sources']), 'season count drift')
    exclusions = Counter(r['reason'] for r in rejected)
    require(exclusions == lock['excluded'], 'quarantine drift')
    rows = [load(line) for line in old.splitlines()] + added
    ids = {r['match_id'] for r in rows}
    # In each league/season, also reject duplicate/opposed identities in a single fixture day.
    physical = {(r['league'], r['season'], r['match_date'],
                 *sorted([r['home_team_id'], r['away_team_id']])) for r in rows}
    require(len(added) == 10699 and len(rows) == len(ids) == len(physical) == 15942,
            'invalid overlap or archive size')
    names = {}
    for r in rows:
        for side in ('home', 'away'):
            name = r[side+'_name']
            names.setdefault((r['league'], near_signature(name)), set()).add(name)
    # No fuzzy matches or alias merges; list lookalikes for manual evidence review separately.
    variants = {':'.join(key): sorted(v) for key, v in names.items() if len(v)>1}
    all_meta = catalog['sources']+lock['sources']
    sort = lambda r: (r['league'],r['season'],r['match_date'],r['match_id'])
    payload = b''.join(stable(r)+b'\n' for r in sorted(rows,key=sort))
    catalog.update(sources=all_meta, historical_ft=len(rows), fixtures_only=catalog['fixtures_only']+len(fixtures),
                   quarantined=catalog['quarantined']+len(rejected),
                   earlier_seasons_added=len(added), readme_sha256=sha(readme),
                   as_of=max(r['observed_at_utc'] for r in all_meta),
                   expansion_lock_sha256=sha((HERE/'input-lock.json').read_bytes()),
                   identity_policy='EXACT_NORMALIZED_NAMES_ONLY_NO_UNAPPROVED_ALIASES')
    output.mkdir(parents=True,exist_ok=True)
    for name, data in {
        'openfootball-ft.jsonl.gz': compress(payload, compresslevel=9, mtime=0),
        'openfootball-archive-summary.json': stable(catalog)+b'\n',
        'expansion-receipt.json': stable(dict(archive_sha256=sha(payload), rows=len(rows), old=len(rows)-len(added),
            added=len(added), quarantined_new=dict(exclusions), near_name_variants_unmerged=variants,
            live_forecast_admitted=False, verified=False, source_first_publication_known=False))+b'\n',
    }.items():
        (output/name).write_bytes(data)
    return len(payload)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('repo','base','output'):
        p.add_argument(name,type=Path)
    print(build(**vars(p.parse_args())))
