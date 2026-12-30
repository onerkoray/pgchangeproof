"""Compare a verified campaign with acceptance criteria that its first signed interval committed to."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import journal
from recovery_review import CLI, DAILY, DAILY_TRUST, MAJORS, check, exact, fields, integer, verified
from stress_review import read, unique

SHAPE = dict(recovery_point="max_unreconciled_rows",
             recovery_time="max_restart_us max_failover_through_write_us",
             load="min_updates_per_minute max_statement_us max_hourly_p95_us",
             resources="max_runner_growth_kib max_postmaster_growth_kib max_relation_growth_bps "
                       "max_wal_per_update_growth_bps",
             maintenance="min_checkpoints min_autovacuum")


def criteria(raw,minutes):
    doc=json.loads(raw,object_pairs_hook=unique)
    fields(doc,"schema minutes "+" ".join(SHAPE))
    exact([doc["schema"],doc["minutes"]],["pgchangeproof.acceptance/1",minutes])
    for group,names in SHAPE.items():
        fields(doc[group],names)
        for value in doc[group].values():
            integer(value,0,2**40)
    return {k:v for group in SHAPE for k,v in doc[group].items()}


def bps(new,old):
    return new*10000//max(1,old)


def measure(row,raw):
    """Use the second hour as the warm reference when a run has more than two hours."""
    hours=row["hours"]
    base=hours[1] if len(hours)>2 else hours[0]
    samples=raw["samples"]
    anchor=samples[min(119,len(samples)-1)]["stats"]["relation_bytes"]
    last=hours[-1]
    return dict(max_unreconciled_rows=raw["rows"]-min(c["matched_rows"] for c in raw["recovery"]),
                max_restart_us=max(c["ready_us"] for c in raw["recovery"]),
                max_failover_through_write_us=max(d["through_write_us"] for d in row["drills"]),
                min_updates_per_minute=row["min_per_minute"],
                max_statement_us=row["summary"]["max_us"],
                max_hourly_p95_us=max(h["median_p95_us"] for h in hours),
                max_runner_growth_kib=max(0,last["runner_peak_kib"]-base["runner_peak_kib"]),
                max_postmaster_growth_kib=max(0,last["postmaster_peak_kib"]-base["postmaster_peak_kib"]),
                max_relation_growth_bps=bps(samples[-1]["stats"]["relation_bytes"],anchor),
                max_wal_per_update_growth_bps=bps(last["wal_bytes"]*base["updates"],
                                                  base["wal_bytes"]*last["updates"]),
                min_checkpoints=row["summary"]["checkpoints"],
                min_autovacuum=row["summary"]["autovacuum"])


def decide(limits,observed):
    exact(sorted(limits),sorted(observed))
    return sorted(k for k,v in observed.items()
                  if (v<limits[k] if k.startswith("min_") else v>limits[k]))


def assess(run,pin,minutes=1440,cli=CLI,*,bound_binary=None):
    progress,final=journal.reconcile(run,pin,minutes,cli,binary=bound_binary)
    raw=read(run/"acceptance.json",8192)
    _,committed=journal.recorded_engine(run/"journal",minutes)
    exact(journal.digest(raw),committed)
    limits=criteria(raw,minutes)
    results=[]
    for major,row in zip(MAJORS,final["results"],strict=True):
        _,doc,_=verified(run/"soak",f"pg{major}.json",run/"lab.pub",cli)
        observed=measure(row,doc)
        results.append(dict(postgres=row["postgres"],observed=observed,exceeded=decide(limits,observed)))
    check(progress["common_minutes"]==minutes)
    return dict(schema="pgchangeproof.daily-assessment/1",criteria_sha256=committed,minutes=minutes,
                daily_profile=final["daily_profile"],admission=False,limits=limits,results=results,
                accepted=final["daily_profile"] and not any(r["exceeded"] for r in results))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",default=DAILY,type=Path)
    parser.add_argument("--key-sha256",help="Independently pinned lab.pub digest. Defaults to the key imported for this version.")
    a=parser.parse_args()
    try:
        report=assess(a.run,a.key_sha256 or journal.digest(read(DAILY_TRUST,8192)))
    except (OSError,ValueError,TypeError,KeyError,IndexError,RecursionError,OverflowError,subprocess.SubprocessError):
        parser.exit(3,"Campaign or acceptance criteria could not be verified.\n")
    print(json.dumps(report,indent=2,sort_keys=True))
    sys.exit(0 if report["accepted"] else 1)
