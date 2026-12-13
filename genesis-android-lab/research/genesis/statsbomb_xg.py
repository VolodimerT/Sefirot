"""Private offline Hudl StatsBomb archive adapter; retrospective evidence only."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import timedelta
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit

from research.genesis.forward import no_duplicates, read, sha
from research.genesis.xg import fit_partition, geometry_bucket
from sefirot.contracts import digest, strict, time

TERMS = "https://github.com/hudl/open-data/blob/master/LICENSE.pdf"
BASE = "https://raw.githubusercontent.com/hudl/open-data/"
SHA1 = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
MATCH = re.compile(r"[1-9][0-9]{0,14}")
CLOCK = re.compile(r"[0-9]{2}:[0-5][0-9]:[0-5][0-9](?:\.[0-9]{1,6})?")
OUTCOMES = {
    "Goal", "Blocked", "Off T", "Post", "Saved", "Wayward", "Saved Off Target",
    "Saved to Post",
}
LOCAL_USE = "AUTHORIZED_NONCOMMERCIAL_LOCAL_ANALYSIS_ONLY"


def _exact_url(url):
    if not isinstance(url, str):
        raise ValueError("kickoff evidence must be HTTPS")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("kickoff evidence must be HTTPS")


def _data(path, expected):
    raw = path.read_bytes()
    if sha(raw) != expected:
        raise ValueError("event archive SHA-256 mismatch")
    data = json.loads(raw, object_pairs_hook=no_duplicates)
    if not isinstance(data, list):
        raise ValueError("event archive must be a JSON array")
    return data


def _named(obj, label):
    if not isinstance(obj, dict) or not isinstance(obj.get("name"), str):
        raise ValueError(f"{label} name missing")
    return obj["name"]


def archived_shots(events, match_id, archive_observed_at, synthetic):
    """Normalize only regular-period open-play shots, no absolute shot time invented."""
    excluded = Counter()
    rows, seen = [], set()
    has_regulation_end = False
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("event object required")
        event_type = _named(event.get("type"), "event type")
        if event_type == "Half End" and type(event.get("period")) is int and event["period"] == 2:
            has_regulation_end = True
        if event_type != "Shot":
            continue
        shot_id = event.get("id")
        if not isinstance(shot_id, str) or not shot_id or shot_id != shot_id.strip() or shot_id in seen:
            raise ValueError("missing or duplicate shot ID")
        seen.add(shot_id)
        period = event.get("period")
        period_clock = event.get("timestamp")
        if (type(period) is not int or period not in (1, 2, 3, 4, 5)
                or not isinstance(period_clock, str) or not CLOCK.fullmatch(period_clock)):
            raise ValueError("invalid shot period clock")
        if period not in (1, 2):
            excluded["NOT_REGULATION_PERIOD"] += 1
            continue
        data = event.get("shot")
        if not isinstance(data, dict):
            raise ValueError("shot payload required")
        if _named(data.get("type"), "shot type") != "Open Play":
            excluded["NOT_OPEN_PLAY"] += 1
            continue
        outcome = _named(data.get("outcome"), "shot outcome")
        if outcome not in OUTCOMES:
            raise ValueError("unrecognized shot outcome")
        xy = event.get("location")
        if not isinstance(xy, list) or len(xy) != 2 or not all(
            type(n) in (int, float) and math.isfinite(n) and 0 <= n <= bound
            for n, bound in zip(xy, (120, 80))
        ):
            raise ValueError("invalid 120×80 shot location")
        x, y = (xy[0] * (105/120), xy[1] * (68/80))
        bucket = geometry_bucket(x, y)
        row = {
            "match_id": "statsbomb:" + match_id, "shot_id": shot_id, "x": x, "y": y,
            "period": period, "period_clock": period_clock, "goal": outcome == "Goal",
            "features_observed_at": archive_observed_at, "label_observed_at": archive_observed_at,
            "synthetic": synthetic,
        }
        rows.append((row, bucket))
    if not has_regulation_end:
        raise ValueError("archive has no end of regulation")
    return rows, excluded


def retrospective(manifest, directory, now):
    strict(manifest, ("schema", "synthetic", "source", "kickoff_split",
                      "captured_as_of", "matches"))
    if manifest["schema"] != "genesis-statsbomb-archive-v1" or type(manifest["synthetic"]) is not bool:
        raise ValueError("recognized manifest and explicit boolean provenance required")
    synthetic = manifest["synthetic"]
    source = manifest["source"]
    strict(source, ("commit", "terms_url", "terms_sha256", "use_declaration"))
    if (source["terms_url"] != TERMS or not SHA1.fullmatch(source["commit"])
            or not SHA256.fullmatch(source["terms_sha256"])
            or source["use_declaration"] != LOCAL_USE):
        raise ValueError("expected pinned source, official terms evidence and local-use declaration")
    split, as_of = time(manifest["kickoff_split"]), time(manifest["captured_as_of"])
    if not split < as_of <= now:
        raise ValueError("invalid retrospective split or capture horizon")
    if not isinstance(manifest["matches"], list) or not manifest["matches"]:
        raise ValueError("explicit match files required")
    train, hold = [], []
    ids, receipts = set(), []
    excluded = Counter()
    directory = directory.resolve()
    for match in manifest["matches"]:
        strict(match, ("match_id", "kickoff_utc", "kickoff_source_url", "events_url",
                       "events_sha256", "archive_observed_at"))
        identifier = match["match_id"]
        if not isinstance(identifier, str) or not MATCH.fullmatch(identifier) or identifier in ids:
            raise ValueError("invalid or duplicate StatsBomb match ID")
        ids.add(identifier)
        _exact_url(match["kickoff_source_url"])
        required = BASE + source["commit"] + f"/data/events/{identifier}.json"
        if match["events_url"] != required or not SHA256.fullmatch(match["events_sha256"]):
            raise ValueError("event URL not pinned to the official commit and match")
        kickoff, observed = time(match["kickoff_utc"]), time(match["archive_observed_at"])
        if not kickoff + timedelta(minutes=90) <= observed <= as_of:
            raise ValueError("receipt precedes regulation minimum or exceeds capture horizon")
        f = (directory / (identifier + ".json")).resolve()
        if f.parent != directory:
            raise ValueError("event file escapes input directory")
        rows, counts = archived_shots(_data(f, match["events_sha256"]), identifier,
                                      match["archive_observed_at"], synthetic)
        excluded.update(counts)
        (train if kickoff < split else hold).extend(rows)
        receipts.append(match)
    sort_key = lambda pair: (pair[0]["match_id"], pair[0]["shot_id"])
    train.sort(key=sort_key)
    hold.sort(key=sort_key)
    fit = fit_partition(train, hold)
    # The aggregate report intentionally carries no underlying shot records,
    # per-shot predictions, event bodies, player details or proprietary xG.
    fit.pop("predictions")
    result = {
        "schema": "genesis-statsbomb-retrospective-xg-v1", "synthetic": synthetic,
        "scope": "SYNTHETIC_MECHANICS" if synthetic else "PRIVATE_RETROSPECTIVE_ONLY",
        "provider_attribution": "Hudl StatsBomb Open Data",
        "publication_requires_provider_attribution_and_logo": True,
        "chronology": "MATCH_KICKOFF_SPLIT_ONLY_NOT_POINT_IN_TIME_AVAILABILITY",
        "independent_permission_verified_by_program": False,
        "event_wallclock_available": False, "prospective_proof": False,
        "kickoff_split": manifest["kickoff_split"], "captured_as_of": manifest["captured_as_of"],
        "capture_evidence_sha256": digest(sorted(receipts, key=lambda m: m["match_id"])),
        "source": source, "excluded": dict(sorted(excluded.items())),
        "training_shots": len(train), "holdout_shots": len(hold),
        "training_matches": len({r["match_id"] for r, _ in train}),
        "holdout_matches": len({r["match_id"] for r, _ in hold}),
        **fit,
    }
    result["report_sha256"] = digest(result)
    return result


def main(argv=None):
    from datetime import datetime, timezone
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("--events-dir", required=True, type=Path)
    args = p.parse_args(argv)
    try:
        report = retrospective(read(args.manifest.read_bytes()), args.events_dir,
                               now=datetime.now(timezone.utc))
        print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False))
    except (ValueError, TypeError, OSError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
