"""Authenticate a complete paired high availability study and recompute its metrics."""
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recovery_review import ROOT, CLI, MAJORS, verified, check, integer, fields, array, exact

STORE = ROOT / "ha-recordings"
TRUST = ROOT / "keys/evidence-2.1.0.json"
PROFILES = ("control", "fast")


def times(record, keys):
    for key in keys.split():
        integer(record[key], 1, 180_000_000)


def validate(trial, index, major):
    fields(trial, "pair postgres profile retry_ms setup_us rebuild_us outage cutovers restart_verified cleanup")
    pair = index // 2
    profile = PROFILES[(index + pair) % 2]
    exact([trial["pair"], trial["profile"], trial["retry_ms"], trial["restart_verified"], trial["cleanup"]],
          [pair + 1, profile, 5000 if profile == "control" else 250, True, True])
    check(re.fullmatch(rf"{major}\.[0-9]+", trial["postgres"]))
    times(trial, "setup_us rebuild_us")
    o = trial["outage"]
    fields(o, "gap_bytes isolated_us catchup_us stale_blocked unfenced_blocked continued_writes")
    times(o, "isolated_us catchup_us")
    integer(o["gap_bytes"], 1, 2**34)
    exact([o["stale_blocked"], o["unfenced_blocked"], o["continued_writes"]], [True, True, 5000])
    array(trial["cutovers"], 2)
    for n, event in enumerate(trial["cutovers"], 1):
        fields(event, "timelines fence_us promote_us route_us stop_to_commit_us source_stopped "
                      "remaining_bytes rolled_back duplicate_suppressed rows standby_write_rejected")
        times(event, "fence_us promote_us route_us stop_to_commit_us")
        check(event["stop_to_commit_us"] >= sum(event[k] for k in ("fence_us", "promote_us", "route_us")))
        exact([event[k] for k in ("timelines", "remaining_bytes", "rows", "source_stopped",
                                  "rolled_back", "duplicate_suppressed", "standby_write_rejected")],
              [[n, n+1], 0, 4999 + 2*n, True, True, True, True])


def metrics(selected):
    events = [e for t in selected for e in t["cutovers"]]
    totals = [e["stop_to_commit_us"] for e in events]
    return dict(profile=selected[0]["profile"], cutovers=len(events), median_us=median(totals),
                max_us=max(totals), over_1s=sum(t > 1_000_000 for t in totals),
                median_promotion_us=median(e["promote_us"] for e in events),
                median_route_us=median(e["route_us"] for e in events),
                median_catchup_us=median(t["outage"]["catchup_us"] for t in selected),
                median_rebuild_us=median(t["rebuild_us"] for t in selected))


def summarize(data, major):
    fields(data, "schema engine admission trials")
    exact([data["schema"], data["admission"]], ["pgchangeproof.ha/1", False])
    check(data["engine"] in ("2.1.0","2.2.0","2.3.0"))
    trials = data["trials"]
    array(trials, 8)
    for i, trial in enumerate(trials):
        validate(trial, i, major)
    check(len({t["postgres"] for t in trials}) == 1)
    groups = [[t for t in trials if t["profile"] == p] for p in PROFILES]
    pairs = [[e["stop_to_commit_us"] for t in group for e in t["cutovers"]] for group in groups]
    deltas = [b-a for a, b in zip(*pairs, strict=True)]
    return dict(postgres=trials[0]["postgres"], profiles=list(map(metrics, groups)),
                faster_cutovers=sum(d < 0 for d in deltas), median_paired_delta_us=median(deltas))


def review(store=STORE, trust=TRUST, cli=CLI):
    signers, results, engines = set(), [], set()
    for major in MAJORS:
        signer, data, digest = verified(store, f"pg{major}.json", trust, cli)
        signers.add(signer)
        engines.add(data["engine"])
        results.append(dict(summarize(data, major), sha256=digest))
    check(len(engines) == 1 and len(signers) == 1 and len({r["sha256"] for r in results}) == len(MAJORS))
    return dict(schema="pgchangeproof.ha-review/1", admission=False, signer=signers.pop(), results=results)


if __name__ == "__main__":
    try:
        print(json.dumps(review(), indent=2, sort_keys=True))
    except (KeyError, TypeError, ValueError, OSError, RecursionError, subprocess.SubprocessError):
        print("Invalid high availability evidence.", file=sys.stderr)
        sys.exit(3)
