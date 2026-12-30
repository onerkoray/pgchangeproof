"""Recompute availability and durability from signed three-replica failover trials."""
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from recovery_review import ROOT, MAJORS, CLI, fields, exact, check, integer, verified
from release_info import VERSION
from stress_review import array, median, read, unique

STORE = ROOT/"failover-recordings"
TRUST = ROOT/"keys/evidence-2.4.0.json"
CRITERIA = ROOT/"ops/failover-acceptance.json"
ENGINES = tuple(dict.fromkeys(("2.4.0",VERSION)))
LIMITS = ("trials_per_major max_missing_acknowledged max_acknowledged_without_quorum "
          "max_unplanned_outage_ms max_planned_outage_ms max_degraded_gap_ms")
# Name, evidence fields and the availability class of each fault, in execution order.
FAULTS = (("baseline","","degraded"),
          ("one_way_to_standby","dropped_frames","degraded"),
          ("one_way_from_standby","dropped_frames","degraded"),
          ("loss_and_delay","dropped_frames","degraded"),
          ("slow_standby_storage","operations_per_second","degraded"),
          ("primary_without_quorum","quiet","unplanned"),
          ("primary_loss_during_partition","stale_gap_bytes rejected promoted timeline "
           "isolated_writer_pending quiet","unplanned"),
          ("last_standby_power_loss","quiet","unplanned"),
          ("former_primary_return","fence_verified_from_client divergent_rows_removed rewound","degraded"),
          ("planned_switchback","promoted timeline","planned"),
          ("full_primary_disk","free_blocks statement_rejected outcome","degraded"),
          ("repeated_primary_loss","promoted timeline","unplanned"))
FIXED = dict(schema="pgchangeproof.failover/1",admission=False,topology="four-qemu-guests",storage="virtio-ext4",
             quorum="ANY 1",commit="remote_apply",restart_verified=True,checksums_verified=True,cleanup=True)
FACTS = dict(primary_loss_during_partition=dict(rejected="east",promoted="west",timeline=2,
                                                isolated_writer_pending=True),
             former_primary_return=dict(fence_verified_from_client=True,divergent_rows_removed=1,rewound="north"),
             planned_switchback=dict(promoted="north",timeline=3),
             full_primary_disk=dict(statement_rejected=True),
             repeated_primary_loss=dict(timeline=4))


def criteria(path=CRITERIA):
    doc = json.loads(read(path,8192),object_pairs_hook=unique)
    fields(doc,"schema "+LIMITS)
    exact(doc.pop("schema"),"pgchangeproof.failover-acceptance/1")
    for value in doc.values():
        integer(value,0,10**7)
    check(doc["trials_per_major"] >= 3)
    return doc


def gap(times, opened, closed):
    """Longest interval without an acknowledgement that ends inside a fault window.

    The next fault owns an interval that outlasts this window."""
    return max(b-a for a,b in zip(times,times[1:]) if opened < b <= closed)


def timeline(clients):
    array(clients,2)
    for number,client in enumerate(clients,1):
        fields(client,"id ack_ms errors")
        exact(client["id"],number)
        integer(client["errors"],0,10**6)
        times = client["ack_ms"]
        check(isinstance(times,list) and 30 <= len(times) <= 100000)
        previous = 0
        for value in times:
            integer(value,previous+1,2**40)
            previous = value
    return [c["ack_ms"] for c in clients]


def window(item, low, high):
    integer(item["from_ms"],low,high)
    integer(item["to_ms"],item["from_ms"]+1,high)


def fault(event, spec, clock, acks):
    name,extra,kind = spec
    fields(event,"name from_ms to_ms controller_us "+extra)
    exact(event["name"],name)
    window(event,clock,2**40)
    integer(event["controller_us"],1,3_600_000_000)
    opened,closed = event["from_ms"],event["to_ms"]
    exact({k:event[k] for k in FACTS.get(name,{})},FACTS.get(name,{}))
    if "dropped_frames" in event:
        integer(event["dropped_frames"],1,10**7)
    if name == "primary_loss_during_partition":
        integer(event["stale_gap_bytes"],1,2**34)
    if name == "slow_standby_storage":
        integer(event["operations_per_second"],1,1000)
    if name == "full_primary_disk":
        integer(event["free_blocks"],0,15)
        check(event["outcome"] in ("statement","restart"))
    if name == "repeated_primary_loss":
        check(event["promoted"] in ("east","west"))
    for times in acks:
        check(sum(opened <= t <= closed for t in times) >= 2)
    result = dict(name=name,kind=kind,longest_gap_ms=max(gap(t,opened,closed) for t in acks))
    if "quiet" in event:
        fields(event["quiet"],"from_ms to_ms")
        window(event["quiet"],opened,closed)
        check(event["quiet"]["to_ms"]-event["quiet"]["from_ms"] >= 4000)
        result["acknowledged_without_quorum"] = sum(event["quiet"]["from_ms"] < t < event["quiet"]["to_ms"]
                                                    for times in acks for t in times)
    return result


def validate(data, major):
    fields(data," ".join([*FIXED,"engine postgres kernel seed image_sha256 events clients ledger controller_us"]))
    exact({k:data[k] for k in FIXED},FIXED)
    check(data["engine"] in ENGINES and re.fullmatch(rf"{major}\.[0-9]+",data["postgres"]))
    check(re.fullmatch(r"[0-9][0-9a-z.-]{2,63}",data["kernel"]))
    check(re.fullmatch("[0-9a-f]{64}",data["image_sha256"]))
    integer(data["seed"],1,2**31)
    integer(data["controller_us"],1,3_600_000_000)
    acks = timeline(data["clients"])
    array(data["events"],len(FAULTS))
    clock,faults = 0,[]
    for event,spec in zip(data["events"],FAULTS,strict=True):
        faults.append(fault(event,spec,clock,acks))
        clock = event["to_ms"]
    check(sum(e["controller_us"] for e in data["events"]) <= data["controller_us"])
    array(data["ledger"],2)
    missing = 0
    for row,client in zip(data["ledger"],data["clients"],strict=True):
        fields(row,"id rows acknowledged unknown retried")
        exact([row["id"],row["acknowledged"]],[client["id"],len(client["ack_ms"])])
        for key in ("rows","unknown","retried"):
            integer(row[key],0,10**6)
        missing += max(0,row["acknowledged"]-row["rows"])
        exact(row["rows"],row["acknowledged"]+row["unknown"])
        check(row["unknown"] <= 1)
    return dict(postgres=data["postgres"],seed=data["seed"],image_sha256=data["image_sha256"],
                acknowledged=sum(map(len,acks)),missing_acknowledged=missing,
                retried=sum(r["retried"] for r in data["ledger"]),
                client_errors=sum(c["errors"] for c in data["clients"]),faults=faults)


def exceeded(trial, limits):
    names = []
    if trial["missing_acknowledged"] > limits["max_missing_acknowledged"]:
        names.append("missing_acknowledged")
    for item in trial["faults"]:
        ceiling = "max_degraded_gap_ms" if item["kind"] == "degraded" else f"max_{item['kind']}_outage_ms"
        if item["longest_gap_ms"] > limits[ceiling]:
            names.append(item["name"])
        if item.get("acknowledged_without_quorum",0) > limits["max_acknowledged_without_quorum"]:
            names.append(item["name"]+":quorum")
    return names


def review(store=STORE, trust=TRUST, cli=CLI, limits=None):
    limits = limits or criteria()
    count = limits["trials_per_major"]
    expected = {f"pg{m}-{i}.json{s}" for m in MAJORS for i in range(1,count+1) for s in ("",".sig")}
    check(store.is_dir() and {p.name for p in store.iterdir()} == expected)
    signers,digests,images,results = set(),set(),set(),[]
    for major in MAJORS:
        trials,sources = [],set()
        for number in range(1,count+1):
            signer,data,digest = verified(store,f"pg{major}-{number}.json",trust,cli)
            check(digest not in digests)
            digests.add(digest)
            signers.add(signer)
            trial = validate(data,major)
            sources.add((trial["postgres"],trial["image_sha256"]))
            trials.append(dict(trial,trial=number,sha256=digest,exceeded=exceeded(trial,limits)))
        check(len(sources) == 1 and len({t["seed"] for t in trials}) == count)
        images.add(sources.pop()[1])
        table = []
        for index,(name,_,kind) in enumerate(FAULTS):
            values = [t["faults"][index]["longest_gap_ms"] for t in trials]
            table.append(dict(name=name,kind=kind,median_ms=median(values),worst_ms=max(values)))
        results.append(dict(postgres=trials[0]["postgres"],trials=trials,summary=table))
    check(len(signers) == 1 and len(images) == len(MAJORS))
    return dict(schema="pgchangeproof.failover-review/1",admission=False,independent_hosts=False,
                signer=signers.pop(),limits=limits,results=results,
                accepted=not any(t["exceeded"] for r in results for t in r["trials"]))


if __name__ == "__main__":
    try:
        report = review()
    except (KeyError,TypeError,ValueError,OSError,RecursionError,subprocess.SubprocessError):
        sys.exit("Invalid failover evidence.")
    print(json.dumps(report,indent=1,sort_keys=True))
    sys.exit(0 if report["accepted"] else 1)
