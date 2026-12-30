"""Read unsigned minute telemetry. Progress is never a completed signed receipt."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from recovery_review import MAJORS, DAY, minute, fields, exact, check, integer
from stress_review import unique, read


def inspect_stream(raw, major):
    check(major in MAJORS and raw.endswith(b"\n"))
    lines=raw[:-1].split(b"\n")
    integer(len(lines),1,DAY)
    previous=None
    elapsed=0
    counts=[0]*4
    slowest=10**9
    worst=0
    for index,line in enumerate(lines,1):
        frame=json.loads(line,object_pairs_hook=unique)
        fields(frame,"minute sample")
        exact(frame["minute"],index)
        sample=frame["sample"]
        event=minute(sample,index,previous if previous is not None else sample["stats"],elapsed,major)
        previous=sample["stats"]
        elapsed=sample["elapsed_us"]
        counts=[n+v for n,v in zip(counts,sample["counts"],strict=True)]
        worst=max(worst,event["p95_us"])
        slowest=min(slowest,event["updates"])
    return dict(major=major,minutes=len(lines),elapsed_us=elapsed,
                progress_sha256=hashlib.sha256(raw).hexdigest(),reported_updates=sum(counts),
                clients=counts,slowest_minute=slowest,worst_minute_p95_us=worst,
                last_wal_counter_bytes=previous["wal_bytes"])


def summarize(folder):
    rows=[inspect_stream(read(folder/f"progress-{v}.jsonl",4*1024**2),v) for v in MAJORS]
    return dict(schema="pgchangeproof.soak-progress/1",admission=False,daily_profile=False,
                reconciled=False,common_minutes=min(r["minutes"] for r in rows),results=rows)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    try:
        print(json.dumps(summarize(parser.parse_args().folder),sort_keys=True,indent=2))
    except (OSError,ValueError,TypeError,AttributeError,IndexError,KeyError,RecursionError,OverflowError):
        parser.exit(3,"Invalid or incomplete progress stream.\n")
