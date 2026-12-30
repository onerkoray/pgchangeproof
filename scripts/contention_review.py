"""Authenticate the complete 1.8 contention matrix and recompute its descriptive statistics."""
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

STORE = ROOT/"contention-recordings"
TRUST = ROOT/"keys/evidence-1.8.0.json"
ROWS, OPS, HOLD = 10_000_000, 256, 30
GROUPS = [(n, stride) for n in (8, 32, 64) for stride in (4, 2)]


def fields(record, names):
    check(type(record) is dict and set(record) == set(names.split()))


def exact(value, expected):
    # Equality alone also accepts true for 1 and 0.0 for 0.
    check(json.dumps(value, sort_keys=True) == json.dumps(expected, sort_keys=True))


def ranks(values):
    ordered = sorted(values)
    return {f"p{p}_us": ordered[(len(values)*p+99)//100-1] for p in (50,95,99)}


def wave(trace, clients, stride, repetition, keys):
    fields(trace, "elapsed_us overlap_us workers")
    elapsed = trace["elapsed_us"]
    integer(elapsed, 1, 900_000_000)
    array(trace["workers"], clients)
    starts, ends, reads, writes = [], [], [], []
    for worker, t in enumerate(trace["workers"]):
        fields(t, "writer start_us end_us us")
        writer = worker % stride == 0
        check(t["writer"] is writer)
        a, b = t["start_us"], t["end_us"]
        integer(a, 1, elapsed)
        integer(b, a+1, elapsed)
        starts.append(a)
        ends.append(b)
        array(t["us"], OPS)
        for us in t["us"]:
            integer(us, 1, b-a+1)
        check(sum(t["us"]) <= b-a+OPS)
        (writes if writer else reads).extend(t["us"])
        if writer:
            for i in range(OPS):
                if i % 4 == 0:
                    keys.add(11 + (worker+i//4+repetition) % 32)
                else:
                    keys.add(43 + (worker*104729+i*104743+repetition*1000003) % (ROWS-42))
    overlap = min(ends)-max(starts)
    check(overlap > 0)
    exact(trace["overlap_us"], overlap)
    return dict(elapsed_us=elapsed, overlap_us=overlap, qps=clients*OPS*1000000//elapsed,
                read=ranks(reads), write=ranks(writes))


def verify_locks(d):
    array(d["deadlocks"], 3)
    for i, cycle in enumerate(d["deadlocks"]):
        wait = cycle["resolution_us"]
        integer(wait, 1, 10_000_000)
        exact(cycle, dict(before=2*i, after_survivor=[2*i+1]*2, after_retry=[2*i+2]*2,
                          victims=1, commits=1, sqlstate="40P01", resolution_us=wait))
    hold = d["long"]
    fields(hold, "age_us wait_us both_blocked_polls write_timeout_us ddl_timeout_us "
           "timeout_sqlstate dirty_reads snapshot_values visible_value final ddl_applied")
    for field, minimum in (("age_us", HOLD*1000000), ("wait_us", (HOLD-1)*1000000)):
        array(hold[field], 2)
        for duration in hold[field]:
            integer(duration, minimum, 140_000_000)
    check(max(hold["wait_us"]) <= max(hold["age_us"])+1_000_000)
    integer(hold["both_blocked_polls"], 1, HOLD*10+1)
    for name in ("write_timeout_us", "ddl_timeout_us"):
        integer(hold[name], 190000, 8_000_000)
    for name, expected in dict(timeout_sqlstate="55P03", dirty_reads=0, snapshot_values=[0,0],
                               visible_value=1, final=[1001,1,1], ddl_applied=False).items():
        exact(hold[name], expected)


def summarize(d, major):
    fields(d, "schema runtime engine postgres rows operations hold_seconds table_bytes groups "
           "committed_updates verified_keys final_sum long deadlocks cleanup")
    check(re.fullmatch(rf"{major}\.[0-9]+", d["postgres"]))
    for field, expected in dict(schema="pgchangeproof.contention/1", engine="1.8.0", runtime="native-lab",
                                rows=ROWS, operations=OPS, hold_seconds=HOLD, cleanup=True).items():
        exact(d[field], expected)
    integer(d["table_bytes"], ROWS*40, 2**40)
    verify_locks(d)
    keys, groups = set(), []
    reads = writes = 0
    array(d["groups"], len(GROUPS))
    for group, (clients, stride) in zip(d["groups"], GROUPS):
        fields(group, "clients writers rounds")
        writers = clients//stride
        exact([group["clients"], group["writers"]], [clients, writers])
        array(group["rounds"], 3)
        rounds = [wave(t, clients, stride, i, keys) for i,t in enumerate(group["rounds"])]
        reads += (clients-writers)*OPS*3
        writes += writers*OPS*3
        roles = {role: {k: median([r[role][k] for r in rounds]) for k in rounds[0][role]}
                 for role in ("read","write")}
        groups.append(dict(clients=clients, readers=clients-writers, writers=writers, rounds=rounds,
                           qps=median([r["qps"] for r in rounds]), **roles))
    exact([d["verified_keys"], d["committed_updates"], d["final_sum"]], [len(keys),writes,writes+1015])
    return dict(postgres=d["postgres"], rows=ROWS, table_bytes=d["table_bytes"], groups=groups,
                reads=reads, writes=writes, verified_keys=len(keys), final_sum=d["final_sum"],
                deadlocks=d["deadlocks"], long=d["long"], cleanup=True)


def review(store=STORE, trust=TRUST, cli=CLI):
    results, signers = [], set()
    for major in (16,17,18):
        name = f"pg{major}.json"
        raw = read(store/name, 16*1024**2)
        signature = read(store/(name+".sig"), 8192)
        with tempfile.TemporaryDirectory() as tmp:
            path, sig = Path(tmp)/name, Path(tmp)/(name+".sig")
            path.write_bytes(raw)
            sig.write_bytes(signature)
            proc = subprocess.run([cli,"verify-file","--pubkey",trust,"--file",path,"--sig",sig],
                                  capture_output=True,timeout=30,check=True)
        identity = json.loads(proc.stdout)["key_id"]
        check(re.fullmatch("[a-f0-9]{16}", identity))
        signers.add(identity)
        result = summarize(json.loads(raw, object_pairs_hook=unique), major)
        results.append(dict(result,sha256=hashlib.sha256(raw).hexdigest()))
    check(len(signers)==1)
    return dict(schema="pgchangeproof.contention-review/1", signer=signers.pop(),
                admission=False, operations=OPS, hold_seconds=HOLD, results=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=STORE)
    parser.add_argument("--pubkey", type=Path, default=TRUST)
    parser.add_argument("--verifier", type=Path, default=CLI)
    a = parser.parse_args()
    try:
        print(json.dumps(review(a.store,a.pubkey,a.verifier), sort_keys=True, indent=2))
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError,OSError,subprocess.SubprocessError):
        parser.exit(3, "Invalid or incomplete signed contention matrix.\n")
