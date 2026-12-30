"""Verify signed stress samples, then evaluate individual PostgreSQL and concurrency tiers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get("PCP_BIN", ROOT/"bin/pgchangeproof"))
STORE = ROOT/"stress-recordings"
TRUST = ROOT/"keys/evidence-1.7.0.json"
PHASES = ("baseline", "control", "index_loss", "restored")
LIMIT = 32 * 1024**2


def check(value):
    if not value:
        raise ValueError("invalid stress data")


def integer(n, low, high):
    check(type(n) is int and low <= n <= high)


def array(items, count):
    check(isinstance(items, list) and len(items) == count)


def median(values):
    return int(statistics.median(values))


def mad(values):
    middle = median(values)
    return median([abs(n-middle) for n in values])


def window(w, count, blocked=0):
    check(set(w) == {"elapsed_us","latency_us","blocked"})
    integer(w["elapsed_us"],1,900_000_000)
    integer(w["blocked"],blocked,blocked)
    times = w["latency_us"]
    array(times,count)
    for us in times:
        integer(us,1,w["elapsed_us"])
    ordered = sorted(times)
    ranks = [ordered[(p*count+99)//100-1] for p in (50,95,99)]
    return dict(zip(("p50_us","p95_us","p99_us"),ranks),qps=count*1_000_000//w["elapsed_us"])


def assess(pairs, floor_us, relative_bps, throughput_bps):
    """Positive deltas mean worse performance. Count paired exceedances, never pooled ranks."""
    latency = [b["p95_us"]-a["p95_us"] for a,b in pairs]
    base = [a["p95_us"] for a,b in pairs]
    drops = [round(10000*(a["qps"]-b["qps"])/max(1,a["qps"])) for a,b in pairs]
    def classify(values, tolerance, noise):
        limit = max(tolerance,noise)
        hits = sum(x > limit for x in values)
        center = median(values)
        if center > limit and 3*hits >= 2*len(values):
            state = "regression"
        elif noise > tolerance or center > tolerance or hits:
            state = "unstable"
        else:
            state = "within_tolerance"
        return dict(state=state, median=center, threshold=limit, noise=noise, exceeded=hits, pairs=values)
    delay = classify(latency,max(floor_us,(median(base)*relative_bps+9999)//10000),
                     3*max(mad(base),mad(latency)))
    capacity = classify(drops,throughput_bps,3*mad(drops))
    states = {delay["state"], capacity["state"]}
    state = next(k for k in ("regression","unstable","within_tolerance") if k in states)
    return dict(state=state,latency_us=delay,throughput_drop_bps=capacity)


def plan(p):
    check(set(p)=={"node","filtered","blocks","lookup_index"})
    check(p["node"] in ("Index Scan","Bitmap Heap Scan","Seq Scan","Gather","Index Only Scan"))
    check(type(p["lookup_index"]) is bool)
    integer(p["blocks"],0,10_000_000)
    integer(p["filtered"],0,2_000_000)


def suggestions(comp, plans, lock, lock_ms):
    items = []
    def advise(code, priority, reason, action):
        items.append(dict(code=code,priority=priority,reason=reason,action=action))
    missing = all(a["lookup_index"] and not b["lookup_index"] for a,b,c in plans)
    if missing:
        advise("LOOKUP_PATH_LOST","high","The composite lookup disappeared in every changed plan.",
               "Retain the composite index until a replacement serves both lookup keys. Recheck buffer usage.")
    if comp["index_loss"]["latency_us"]["state"]=="regression":
        advise("P95_REGRESSION","high","Paired p95 exceeded the noise-adjusted threshold repeatedly.",
               "Compare plans at the same client count. Rehearse the change again after restoring the access path.")
    if comp["index_loss"]["throughput_drop_bps"]["state"]=="regression":
        advise("CAPACITY_DROP","high","Repeated throughput loss exceeded the configured budget.",
               "Check CPU and buffer pressure under peak concurrency before scheduling this migration.")
    if lock["p95_us"] > lock_ms*1000:
        advise("LOCK_DRILL","medium","A deliberately held exclusive lock exceeded the wait budget.",
               "Set a bounded lock timeout and move long work outside the exclusive section.")
    if any(not c["lookup_index"] for a,b,c in plans) or comp["restored"]["state"]=="regression":
        advise("RECOVERY_RECHECK","high","The restored plan or repeated performance did not recover.",
               "Confirm index validity and statistics, then repeat recovery on an isolated runner.")
    if comp["control"]["state"]!="within_tolerance" or any(c["state"]=="unstable" for c in comp.values()):
        advise("REPEAT_NOISY_RUN","review","Control drift or noisy pairs limit attribution.",
               "Repeat on a quiet host. Do not treat a noisy comparison as a clean pass.")
    return items


def summarize(doc, major, floor_us=1000, relative_bps=2000, throughput_bps=2000, lock_ms=100):
    check(set(doc)=={"schema","runtime","engine","postgres","rows","queries","repeats","tiers","lock_hold_ms"})
    check(doc["schema"]=="pgchangeproof.stress/1" and doc["runtime"]=="native-lab" and doc["engine"]=="1.7.0")
    check(major in (16,17,18) and re.fullmatch(str(major)+r"\.[0-9]{1,3}",doc["postgres"]))
    for value,lo,hi in [(doc["rows"],100000,2000000),(doc["queries"],32,128),(doc["repeats"],3,7),
                        (floor_us,0,10000000),(relative_bps,0,100000),(throughput_bps,0,10000),(lock_ms,1,4000)]:
        integer(value,lo,hi)
    check(doc["lock_hold_ms"]==120 and isinstance(doc["tiers"],list) and 1<=len(doc["tiers"])<=4)
    tiers = []
    previous = 0
    for tier in doc["tiers"]:
        check(set(tier)=={"clients","rounds","lock"})
        clients = tier["clients"]
        integer(clients,previous+1,64)
        previous = clients
        count = clients * doc["queries"]
        array(tier["rounds"],doc["repeats"])
        trials, plans = [], []
        for trial in tier["rounds"]:
            check(set(trial)==set(PHASES)|{"plans"})
            array(trial["plans"],3)
            for p in trial["plans"]:
                plan(p)
            plans.append(trial["plans"])
            trials.append({k:window(trial[k],count) for k in PHASES})
        lock = window(tier["lock"],clients,clients)
        check(tier["lock"]["elapsed_us"]>=120000)
        summaries = {k:{m:median([trial[k][m] for trial in trials]) for m in trials[0][k]} for k in PHASES}
        comparisons = {k:assess([(t["baseline"],t[k]) for t in trials],floor_us,relative_bps,throughput_bps)
                       for k in PHASES[1:]}
        actions = suggestions(comparisons,plans,lock,lock_ms)
        tiers.append(dict(clients=clients,queries_per_phase=count*len(trials),windows=summaries,
                          comparisons=comparisons,advice=actions,blocked=clients,lock_p95_us=lock["p95_us"],
                          plan_blocks=[median([p[i]["blocks"] for p in plans]) for i in range(3)],
                          filtered=[median([p[i]["filtered"] for p in plans]) for i in range(3)]))
    return dict(postgres=doc["postgres"],rows=doc["rows"],repeats=doc["repeats"],queries=doc["queries"],tiers=tiers)


def unique(items):
    obj=dict(items)
    check(len(obj)==len(items))
    return obj


def read(path, size):
    check(not path.is_symlink() and path.is_file() and path.stat().st_size<=size)
    raw=path.read_bytes()
    check(0<len(raw)<=size)
    return raw


def review(store=STORE, trust=TRUST, cli=CLI, **limits):
    results = []
    signer = None
    for major in (16,17,18):
        name = f"pg{major}.json"
        raw = read(store/name,LIMIT)
        signature = read(store/(name+".sig"),8192)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/name
            sig = Path(tmp)/(name+".sig")
            path.write_bytes(raw)
            sig.write_bytes(signature)
            proc = subprocess.run([cli,"verify-file","--pubkey",trust,"--file",path,"--sig",sig],
                                  capture_output=True,timeout=30,check=True)
        identity = json.loads(proc.stdout)["key_id"]
        if signer is None:
            signer = identity
        check(signer==identity)
        result=summarize(json.loads(raw,object_pairs_hook=unique),major,**limits)
        result["sha256"]=hashlib.sha256(raw).hexdigest()
        results.append(result)
    check(len({(r["rows"],r["queries"],r["repeats"],tuple(t["clients"] for t in r["tiers"])) for r in results})==1)
    return dict(schema="pgchangeproof.stress-review/1",signer=signer,admission=False,
                limits=dict(dict(floor_us=1000,relative_bps=2000,throughput_bps=2000,lock_ms=100),**limits),
                results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store",type=Path,default=STORE)
    parser.add_argument("--pubkey",type=Path,default=TRUST)
    parser.add_argument("--verifier",type=Path,default=CLI)
    for arg in ("floor-us","relative-bps","throughput-bps","lock-ms"):
        parser.add_argument("--"+arg,type=int)
    a = parser.parse_args()
    limits={k:v for k,v in vars(a).items() if type(v) is int}
    try:
        print(json.dumps(review(a.store,a.pubkey,a.verifier,**limits),sort_keys=True,indent=2))
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError,OSError,subprocess.SubprocessError):
        parser.exit(3,"Invalid or incomplete signed stress matrix.\n")


if __name__=="__main__":
    main()
