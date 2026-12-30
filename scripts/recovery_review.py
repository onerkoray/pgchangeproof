"""Reconcile signed soak and recovery evidence without contacting a server."""
import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from release_info import VERSION
from stress_review import CLI, check, array, integer, median
from contention_review import exact, fields
from endurance_review import verified, snapshot, probe, recoveries

TRUST = ROOT/"keys/evidence-2.0.0.json"
DAILY_TRUST = ROOT/f"keys/daily-{VERSION}.pub"
DAILY = ROOT/f"daily-{VERSION.replace('.','')}"
STORE = DAILY/"soak"
DRILLS = DAILY/"drills"
DAY = 1440
MAJORS = (16,17,18)


@lru_cache(maxsize=4)
def reference(step):
    """Independently regenerate the entire ordered COPY stream for each transaction boundary."""
    integer(step,1,4)
    digest = hashlib.sha256()
    total = 0
    for i in range(1,50001):
        n = int(step>=2 and i<=5000)+2*int(step>=3 and 5000<i<=15000)+int(step==4 and i==1)
        total += n
        if i>1:
            digest.update(b"\n")
        digest.update(f"{i}\t{n}\t".encode()+b"r"*64)
    return dict(rows=50000,markers=list(range(1,step+1)),total=total,sha256=digest.hexdigest())


def common(d,major,kind):
    exact(d["schema"],"pgchangeproof."+kind+"/1")
    check(d["engine"] in ("2.0.0","2.1.0","2.2.0","2.3.0",VERSION))
    check(d["cleanup"] is True)
    check(re.fullmatch(rf"{major}\.[0-9]+",d["postgres"]))


def drill(d,major):
    fields(d,"schema engine postgres backup lag failover pitr cleanup")
    common(d,major,"recovery")
    b = d["backup"]
    fields(b,"initial physical logical verified damaged_copy_rejected manifest_sha256 "
             "dump_sha256 base_backup_us physical_ready_us dump_us logical_restore_us")
    for k in ("initial","physical","logical"):
        exact(b[k],reference(1))
    for k in ("manifest_sha256","dump_sha256"):
        check(re.fullmatch("[0-9a-f]{64}",b[k]))
    for k in ("base_backup_us","physical_ready_us","dump_us","logical_restore_us"):
        integer(b[k],1,180_000_000)
    check(b["verified"] is True and b["damaged_copy_rejected"] is True)
    lag = d["lag"]
    fields(lag,"gap_bytes pause_us catchup_us read_only_sqlstate stale_marker "
               "remaining_to_fence_bytes received matched")
    array(lag["gap_bytes"],5)
    for gap in lag["gap_bytes"]:
        integer(gap,1,2**34)
    check(len(set(lag["gap_bytes"]))==1)
    integer(lag["pause_us"],1_000_000,180_000_000)
    integer(lag["catchup_us"],1,60_000_000)
    exact([lag["read_only_sqlstate"],lag["stale_marker"],lag["remaining_to_fence_bytes"],
           lag["received"],lag["matched"]],["25006",1,0,True,True])
    f = d["failover"]
    fields(f,"fenced writable old_timeline new_timeline before promoted restarted "
             "fence_us promotion_us through_write_us")
    exact([f["fenced"],f["writable"],f["old_timeline"],f["new_timeline"]],[True,True,1,2])
    for key in ("before","promoted"):
        exact(f[key],reference(3))
    exact(f["restarted"],reference(4))
    for k in ("fence_us","promotion_us","through_write_us"):
        integer(f[k],1,180_000_000)
    check(f["through_write_us"] >= f["fence_us"]+f["promotion_us"])
    p = d["pitr"]
    fields(p,"expected named timestamp missing_archive_rejected")
    exact(p["expected"],reference(2))
    check(p["missing_archive_rejected"] is True)
    for k in ("named","timestamp"):
        fields(p[k],"ready_us state writable")
        exact(p[k]["state"],reference(2))
        check(p[k]["writable"] is True)
        integer(p[k]["ready_us"],1,180_000_000)
    return dict(postgres=d["postgres"],gap_bytes=max(lag["gap_bytes"]),pause_us=lag["pause_us"],
                catchup_us=lag["catchup_us"],remaining_to_fence_bytes=0,
                fence_us=f["fence_us"],promotion_us=f["promotion_us"],
                through_write_us=f["through_write_us"],physical_backup_us=b["base_backup_us"],
                physical_ready_us=b["physical_ready_us"],dump_us=b["dump_us"],
                logical_restore_us=b["logical_restore_us"],named_us=p["named"]["ready_us"],
                timestamp_us=p["timestamp"]["ready_us"],manifest_sha256=b["manifest_sha256"],
                dump_sha256=b["dump_sha256"],timeline=[1,2],rows=50000,
                damaged_copy_rejected=True,missing_archive_rejected=True)


def interval(events):
    return dict(minutes=len(events),updates=sum(x["updates"] for x in events),
                median_p95_us=median([x["p95_us"] for x in events]),
                worst_p95_us=max(x["p95_us"] for x in events),
                max_us=max(x["max_us"] for x in events),
                wal_bytes=sum(x["wal_bytes"] for x in events),
                checkpoints=sum(x["checkpoints"] for x in events),
                autovacuum=sum(x["autovacuum"] for x in events),
                runner_peak_kib=max(x["runner_kib"] for x in events),
                postmaster_peak_kib=max(x["postmaster_kib"] for x in events))


def minute(frame,index,previous,clock,major):
    fields(frame,"elapsed_us counts latency stats runner_kib postmaster_kib")
    elapsed = frame["elapsed_us"]
    integer(elapsed,index*60_000_000-1,index*60_000_000+5_000_000)
    counts = frame["counts"]
    array(counts,4)
    for n in counts:
        integer(n,1,2+(elapsed-clock)//100000)
    for k in ("runner_kib","postmaster_kib"):
        integer(frame[k],1,2**40)
    lat=frame["latency"]
    fields(lat,"count p50_us p95_us p99_us max_us")
    exact(lat["count"],sum(counts))
    low=1
    for k in ("p50_us","p95_us","p99_us","max_us"):
        integer(lat[k],low,65_000_000)
        low=lat[k]
    delta=snapshot(frame["stats"],major,previous)
    return dict(updates=sum(counts),p95_us=lat["p95_us"],max_us=lat["max_us"],
                wal_bytes=delta["wal_bytes"],checkpoints=delta["completed"],
                autovacuum=delta["autovacuum"],runner_kib=frame["runner_kib"],
                postmaster_kib=frame["postmaster_kib"])


def soak(d,major,minutes=DAY):
    fields(d,"schema engine runtime postgres seconds rows clients elapsed_us counts disk baseline samples "
             "final forced_checkpoint_us recovery durable_settings cleanup")
    common(d,major,"soak")
    integer(minutes,1,DAY)
    exact([d["seconds"],d["runtime"],d["rows"],d["clients"],d["durable_settings"]],
          [minutes*60,"native-lab",100000,4,True])
    array(d["samples"],minutes)
    clock, totals, events = 0,[0]*4,[]
    previous=d["baseline"]
    snapshot(previous,major)
    for i,frame in enumerate(d["samples"],1):
        events.append(minute(frame,i,previous,clock,major))
        clock,previous=frame["elapsed_us"],frame["stats"]
        for j,n in enumerate(frame["counts"]):
            totals[j]+=n
    exact(totals,d["counts"])
    integer(d["elapsed_us"],max(clock,minutes*60_000_000),clock+20_000_000)
    integer(d["forced_checkpoint_us"],1,65_000_000)
    snapshot(d["final"],major,previous)
    delta=snapshot(d["final"],major,d["baseline"])
    check(delta["wal_bytes"]>0 and delta["wal_syncs"]>0 and delta["wal_records"]>=sum(totals))
    check(delta["completed"]>0 and delta["autovacuum"]>0)
    probe(d["disk"])
    checks=recoveries(d["recovery"])
    hours=[interval(events[i:i+60]) for i in range(0,minutes,60)]
    return dict(postgres=d["postgres"],elapsed_us=d["elapsed_us"],counts=totals,
                updates=sum(totals),summary=interval(events),hours=hours,delta=delta,
                tps=round(sum(totals)*1000000/d["elapsed_us"],2),restarts=checks,
                min_per_minute=min(x["updates"] for x in events),
                runner_first_kib=events[0]["runner_kib"],runner_last_kib=events[-1]["runner_kib"],
                verified_rows=100000,cleanup=True)


def collect(store,drills,trust,cli,minutes=DAY,rounds=3):
    if trust is None:
        trust=DAILY_TRUST if minutes==DAY else TRUST
    integer(rounds,1,3)
    results,signers,seen = [],set(),set()
    for major in MAJORS:
        signer,raw,pin = verified(store,f"pg{major}.json",trust,cli)
        signers.add(signer)
        if minutes==DAY:
            exact(raw["engine"],VERSION)
        row = soak(raw,major,minutes)
        tests=[]
        for i in range(1,rounds+1):
            identity,doc,digest = verified(drills,f"pg{major}-r{i}.json",trust,cli)
            signers.add(identity)
            trial=drill(doc,major)
            exact(doc["engine"],raw["engine"])
            check(trial["postgres"]==row["postgres"] and digest not in seen)
            check(trial["manifest_sha256"] not in seen)
            seen.update((digest,trial["manifest_sha256"]))
            tests.append(dict(trial,round=i,sha256=digest))
        results.append(dict(row,sha256=pin,drills=tests))
    check(len(signers)==1)
    return results,signers.pop()


def binding(results,minutes,rounds):
    return dict(schema="pgchangeproof.resilience-set/1",minutes=minutes,rounds=rounds,
                servers=[dict(postgres=r["postgres"],soak=r["sha256"],
                              drills=[d["sha256"] for d in r["drills"]]) for r in results])


def review(store=STORE,drills=DRILLS,trust=None,cli=CLI,minutes=DAY,rounds=3):
    if trust is None:
        trust=DAILY_TRUST if minutes==DAY else TRUST
    check(store.is_dir() and drills.is_dir())
    rows,signer=collect(store,drills,trust,cli,minutes,rounds)
    identity,manifest,pin=verified(store,"set.json",trust,cli)
    check(identity==signer)
    exact(manifest,binding(rows,minutes,rounds))
    return dict(schema="pgchangeproof.resilience-review/1",minutes=minutes,rounds=rounds,
                daily_profile=minutes==DAY and rounds==3,admission=False,signer=signer,
                set_sha256=pin,results=rows)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store",type=Path,default=STORE)
    parser.add_argument("--drills",type=Path,default=DRILLS)
    parser.add_argument("--pubkey",type=Path)
    parser.add_argument("--verifier",type=Path,default=CLI)
    parser.add_argument("--minutes",type=int,default=DAY)
    parser.add_argument("--rounds",type=int,default=3)
    parser.add_argument("--prepare-set",action="store_true",
                        help="Emit an unsigned digest manifest after verifying individual receipts")
    args=parser.parse_args()
    try:
        params=(args.store,args.drills,args.pubkey,args.verifier,args.minutes,args.rounds)
        if args.prepare_set:
            rows,_=collect(*params)
            report=binding(rows,args.minutes,args.rounds)
        else:
            report=review(*params)
        print(json.dumps(report,sort_keys=True,indent=2))
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError,OSError,
            OverflowError,subprocess.SubprocessError):
        parser.exit(3,"Invalid, incomplete or untrusted recovery evidence.\n")
