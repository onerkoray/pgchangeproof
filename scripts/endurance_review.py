"""Replay the signed 1.9 disk and recovery experiment with no database access."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from stress_review import CLI, array, check, integer, median, read, unique
from contention_review import exact, fields, ranks

STORE = ROOT/"endurance-recordings"
SPACE = ROOT/"wal-recordings"
TRUST = ROOT/"keys/evidence-1.9.0.json"
INTERVAL = 30
DURATION = 1800
COUNTERS = ("wal_bytes wal_records wal_fpi wal_syncs wal_sync_us timed requested completed "
            "checkpoint_buffers checkpoint_write_us checkpoint_sync_us autovacuum "
            "block_reads block_hits block_read_us").split()
GAUGES = ["dead_estimate", "relation_bytes"]


def snapshot(current, major, previous=None):
    fields(current, " ".join(COUNTERS + GAUGES))
    for k in COUNTERS + GAUGES:
        integer(current[k], 0, 2**63-1)
    check(current["relation_bytes"] >= 100000*180)
    if major < 18:
        check(current["completed"] == current["requested"]+current["timed"])
    else:
        check(current["completed"] <= current["requested"]+current["timed"])
    if previous is None:
        return None
    delta = {k: current[k]-previous[k] for k in COUNTERS}
    check(min(delta.values()) >= 0)
    return delta


def distribution(raw, count):
    array(raw, count)
    for n in raw:
        integer(n, 1, 120_000_000)
    return dict(ranks(raw), count=count, max_us=max(raw))


def probe(d):
    fields(d, "bytes write_sync_us direct_read_us readback sync_us")
    exact(d["bytes"], 16*1024**2)
    check(d["readback"] is True)
    for k in ("write_sync_us", "direct_read_us"):
        integer(d[k], 1, 120_000_000)
    return dict(bytes=d["bytes"], write_sync_us=d["write_sync_us"], direct_read_us=d["direct_read_us"],
                write_mib_s=round(16_000_000/d["write_sync_us"],2),
                read_mib_s=round(16_000_000/d["direct_read_us"],2),
                sync=distribution(d["sync_us"],128), readback=True)


def recoveries(cycles):
    array(cycles, 2)
    for i, cycle in enumerate(cycles,1):
        for field in ("stop_us","ready_us"):
            integer(cycle[field],1,70_000_000)
        exact(cycle,dict(cycle=i, stop_us=cycle["stop_us"], ready_us=cycle["ready_us"],
                         markers=list(range(1,i+1)), uncommitted_visible=False,
                         redo=True, matched_rows=100000))
    return cycles


def summarize(d, major, seconds=DURATION):
    integer(seconds, INTERVAL, 7200)
    check(seconds % INTERVAL == 0)
    fields(d, "schema engine runtime postgres seconds rows clients elapsed_us counts disk "
           "baseline samples final forced_checkpoint_us recovery durable_settings cleanup")
    for k,v in dict(schema="pgchangeproof.endurance/1",engine="1.9.0",runtime="native-lab",
                    rows=100000,clients=4,seconds=seconds,durable_settings=True,cleanup=True).items():
        exact(d[k],v)
    check(re.fullmatch(rf"{major}\.[0-9]+",d["postgres"]))
    integer(d["forced_checkpoint_us"],1,65_000_000)
    start = d["baseline"]
    snapshot(start,major)
    prior, clock = start, 0
    array(d["samples"],seconds//INTERVAL)
    totals, windows, latencies = [0]*4, [], []
    for i, frame in enumerate(d["samples"],1):
        fields(frame, "elapsed_us counts latency us stats")
        elapsed = frame["elapsed_us"]
        integer(elapsed, i*INTERVAL*1_000_000-1, (i*INTERVAL+5)*1_000_000)
        counts = frame["counts"]
        array(counts,4)
        for w,n in enumerate(counts):
            integer(n,1,2+(elapsed-clock)//25000)
            totals[w] += n
        values = frame["us"]
        latency = distribution(values,sum(counts))
        exact(frame["latency"],latency)
        latencies.extend(values)
        stats = frame["stats"]
        delta = snapshot(stats,major,prior)
        windows.append(dict(end_us=elapsed,transactions=sum(counts),
                            tps=round(sum(counts)*1_000_000/(elapsed-clock),2),
                            latency=latency,wal_bytes=delta["wal_bytes"],
                            wal_syncs=delta["wal_syncs"],checkpoints=delta["completed"],
                            autovacuum=delta["autovacuum"],dead_estimate=stats["dead_estimate"],
                            relation_bytes=stats["relation_bytes"]))
        prior,clock = stats,elapsed
    exact(d["counts"], totals)
    integer(d["elapsed_us"],clock,clock+10_000_000)
    snapshot(d["final"],major,prior)
    delta = snapshot(d["final"],major,start)
    check(delta["wal_bytes"] > 0 and delta["wal_syncs"] > 0 and delta["wal_records"] >= sum(totals))
    check(delta["completed"] > 0 and delta["requested"] > 0 and delta["autovacuum"] > 0)
    if seconds >= DURATION:
        check(sum(w["checkpoints"] for w in windows)>0)
    trend = None
    if len(windows) >= 20:
        # Fixed five-minute endpoints. Avoid treating a single fast or slow window as a trend.
        first, last = windows[:10], windows[-10:]
        def typical(part):
            return median([w["latency"]["p95_us"] for w in part])
        a,b = typical(first),typical(last)
        trend = dict(first_p95_us=a,last_p95_us=b,change_pct=round((b-a)*100/a,2))
    return dict(postgres=d["postgres"], rows=d["rows"], clients=d["clients"], seconds=seconds,
                elapsed_us=d["elapsed_us"], transactions=sum(totals), client_counts=totals,
                tps=round(sum(totals)*1_000_000/d["elapsed_us"],2),
                latency=distribution(latencies,len(latencies)), trend=trend,
                delta=delta, initial_bytes=start["relation_bytes"],final_bytes=d["final"]["relation_bytes"],
                max_dead_estimate=max(w["dead_estimate"] for w in windows),
                forced_checkpoint_us=d["forced_checkpoint_us"], windows=windows,
                disk=probe(d["disk"]), recovery=recoveries(d["recovery"]),cleanup=True)


def retention(doc, major):
    fields(doc,"schema major interval_seconds frames")
    exact(doc["major"],major)
    exact(doc["interval_seconds"],15)
    exact(doc["schema"],"pgchangeproof.wal-space/1")
    array(doc["frames"],101)
    logical,allocated = [],[]
    for i,frame in enumerate(doc["frames"]):
        fields(frame,"elapsed_us segments logical_bytes allocated_bytes")
        integer(frame["elapsed_us"],i*15_000_000,i*15_000_000+5_000_000)
        integer(frame["segments"],1,65536)
        size = frame["segments"]*16*1024**2
        exact(frame["logical_bytes"],size)
        integer(frame["allocated_bytes"],0,size*2)
        logical.append(size)
        allocated.append(frame["allocated_bytes"])
    return dict(duration_us=doc["frames"][-1]["elapsed_us"]-doc["frames"][0]["elapsed_us"],
                interval_seconds=15,logical_bytes=logical,allocated_bytes=allocated,
                peak_logical_bytes=max(logical),peak_allocated_bytes=max(allocated))


def verified(store, name, trust, cli):
    raw = read(store/name, 24*1024**2 if store != SPACE else 1024**2)
    signature = read(store/(name+".sig"),8192)
    with tempfile.TemporaryDirectory() as td:
        path = Path(td)/name
        sig = Path(td)/(name+".sig")
        path.write_bytes(raw)
        sig.write_bytes(signature)
        proc = subprocess.run([cli,"verify-file","--pubkey",trust,"--file",path,"--sig",sig],
                              capture_output=True, timeout=30, check=True)
    identity = json.loads(proc.stdout)["key_id"]
    check(re.fullmatch("[a-f0-9]{16}",identity))
    return identity,json.loads(raw,object_pairs_hook=unique),hashlib.sha256(raw).hexdigest()


def binding(results, seconds):
    return dict(schema="pgchangeproof.endurance-set/1",seconds=seconds,
                receipts=[dict(postgres=r["postgres"],workload=r["sha256"],space=r["space"]["sha256"])
                          for r in results])


def collect(store, trust, cli, seconds, space):
    results,signers = [],set()
    for major in (16,17,18):
        name = f"pg{major}.json"
        identity,doc,digest = verified(store,name,trust,cli)
        signers.add(identity)
        row = summarize(doc,major,seconds)
        if space is not None:
            check(seconds >= 1500)
            other,watch,pin = verified(space,name,trust,cli)
            signers.add(other)
            row["space"] = dict(retention(watch,major),sha256=pin)
        results.append(dict(row,sha256=digest))
    check(len(signers)==1)
    return results,signers.pop()


def review(store=STORE,trust=TRUST,cli=CLI,seconds=DURATION,space=SPACE):
    results,signer = collect(store,trust,cli,seconds,space)
    pin = None
    if space is not None:
        identity,receipt,pin = verified(store,"set.json",trust,cli)
        check(signer==identity)
        exact(receipt,binding(results,seconds))
    return dict(schema="pgchangeproof.endurance-review/1",signer=signer,seconds=seconds,
                interval_seconds=INTERVAL,release_profile=seconds==DURATION and pin is not None,
                set_sha256=pin,admission=False,results=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store",type=Path,default=STORE)
    parser.add_argument("--pubkey",type=Path,default=TRUST)
    parser.add_argument("--verifier",type=Path,default=CLI)
    parser.add_argument("--seconds",type=int,default=DURATION)
    parser.add_argument("--wal-store",type=Path,help="Include the signed WAL occupancy set")
    parser.add_argument("--prepare-set",action="store_true",
                        help="Emit an unsigned binding of six individually verified files for external signing")
    args = parser.parse_args()
    try:
        space = args.wal_store or (SPACE if args.store.resolve()==STORE.resolve() else None)
        if args.prepare_set:
            check(space is not None)
            results,_ = collect(args.store,args.pubkey,args.verifier,args.seconds,space)
            report = binding(results,args.seconds)
        else:
            report = review(args.store,args.pubkey,args.verifier,args.seconds,space)
        print(json.dumps(report,sort_keys=True,indent=2))
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OSError,
            OverflowError, subprocess.SubprocessError):
        parser.exit(3,"Invalid, incomplete or untrusted endurance matrix.\n")
