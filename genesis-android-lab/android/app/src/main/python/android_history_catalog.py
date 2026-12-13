"""Immutable descriptive archive counts, never an input to live research or VERIFIED."""
from hashlib import sha256
from importlib.resources import files
from research.genesis import forward as f
PIN='8e2c1d0dfffb7a121c475339f707e825ab0b17509f8c2b6309b691f0ad87b63e'
NAME='openfootball-archive-summary.json'

def snapshot():
    raw=files('intelligence_history').joinpath(NAME).read_bytes()
    f.check(len(raw)<32_768 and sha256(raw).hexdigest()==PIN,'Архивная сводка не прошла проверку')
    report=f.read(raw)
    f.check(report['retrospective_only'] is True and report['live_forecast_admitted'] is False and
            report['first_publication_known'] is False, 'Происхождение архивной сводки не подтверждено')
    return dict(report,status='HISTORICAL_CATALOG')
