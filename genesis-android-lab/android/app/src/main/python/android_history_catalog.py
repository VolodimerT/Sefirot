"""Immutable descriptive archive counts, never an input to live research or VERIFIED."""
from hashlib import sha256
from importlib.resources import files
from research.genesis import forward as f
PIN='fd1705435d30ba7139224bf66a3214378e294b093234f1574628a12ec0b5dcdc'
NAME='openfootball-archive-summary.json'

def snapshot():
    raw=files('intelligence_history').joinpath(NAME).read_bytes()
    f.check(len(raw)<32_768 and sha256(raw).hexdigest()==PIN,'Архивная сводка не прошла проверку')
    report=f.read(raw)
    f.check(report['retrospective_only'] is True and report['live_forecast_admitted'] is False and
            report['first_publication_known'] is False, 'Происхождение архивной сводки не подтверждено')
    return dict(report,status='HISTORICAL_CATALOG')
