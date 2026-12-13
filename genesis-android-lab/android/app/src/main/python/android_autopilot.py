"""Describe the actual Android queue without claiming a running or admitted cycle."""
from itertools import islice

from research.genesis import dashboard, forward as f


def status(data, inbox):
    queued = sum(1 for p in islice(inbox.iterdir(), 101)
                 if not p.name.startswith(".") and p.is_dir() and not p.is_symlink())
    last = dashboard.worker_status(data / "worker-status.json")
    observed = last.get("outcomes", {})
    waiting = {"WAITING_INPUT", "WAITING_INPUT_CUTOFF", "WAITING_FT_OBSERVATION", "AWAITING_FT"}
    # Read the same cooldown checkpoint used by the network adapter, including
    # manual foreground syncs which do not create a JobScheduler receipt.
    from android_openliga import config, rate_state
    try:
        configured=config(data) is not None
    except (OSError, ValueError, KeyError, TypeError):
        configured=False
    try:
        rate=rate_state(data / 'openliga-rate.json')
        provider_rate={k:rate[k] for k in ('reason','last_stage','http_status',
                      'last_attempt_utc','next_attempt_utc','network_diagnostic','failure_count') if k in rate}
    except (OSError, ValueError, KeyError, TypeError):
        provider_rate={'reason':'RATE_CHECKPOINT_INVALID'}
    return {
        "scope": f.SCOPE,
        "status": "SECOND_SOURCE_REQUIRED",
        "second_source_required": True,
        "route": "PARTIALLY_AUTOMATED",
        "pending_jobs": sum(n for status, n in observed.items() if status in waiting) if "at" in last else None,
        "job_folders_observed": queued,
        "pending_count_bounded": True,
        "last_poll": last,
        "network_configured": configured,
        "provider_rate": provider_rate if configured else {},
        "automatic_seal_allowed_for_single_source": False,
    }
