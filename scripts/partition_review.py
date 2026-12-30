"""Authenticate the three VM recordings and reconcile client progress."""
from pathlib import Path
import json
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recovery_review import ROOT, MAJORS, CLI, array, check, exact, fields, integer, verified

STORE = ROOT / "partition-recordings"
TRUST = ROOT / "keys/evidence-2.3.0.json"


def validate(data, major):
    fields(data, "schema engine postgres admission topology storage partition cutover image_sha256 cleanup")
    exact([data[k] for k in ("schema","engine","admission","topology","storage","cleanup")],
          ["pgchangeproof.partition/1","2.3.0",False,"two-qemu-guests","initramfs",True])
    check(re.fullmatch(rf"{major}\.[0-9]+", data["postgres"]))
    check(re.fullmatch("[0-9a-f]{64}", data["image_sha256"]))
    loss, switch = data["partition"], data["cutover"]
    fields(loss, "offline_us catchup_us gap_bytes inserted stale_blocked unfenced_blocked bidirectional_loss")
    exact([loss[k] for k in ("inserted","stale_blocked","unfenced_blocked","bidirectional_loss")],
          [1000,True,True,True])
    integer(loss["gap_bytes"],1,2**34)
    for key in ("offline_us","catchup_us"):
        integer(loss[key],1,300_000_000)
    fields(switch, "clients rows missing_acks duplicate_rows vm_exit_confirmed first_ack_us all_writers_done_us "
                   "stop_us promote_us writer_in_transaction remote_apply restart_verified timelines")
    exact([switch[k] for k in ("missing_acks","duplicate_rows","vm_exit_confirmed","writer_in_transaction",
                                "remote_apply","restart_verified","timelines")],[0,0,True,True,True,True,[1,2]])
    for key in ("first_ack_us","all_writers_done_us","stop_us","promote_us"):
        integer(switch[key],1,300_000_000)
    check(switch["promote_us"]+switch["stop_us"]<=switch["first_ack_us"]<=switch["all_writers_done_us"])
    clients=switch["clients"]
    array(clients,2)
    for i, client in enumerate(clients,1):
        fields(client,"id before after retries")
        exact([client["id"],client["after"]],[i,3])
        integer(client["before"],1,10000)
        integer(client["retries"],0,10000)
    before=sum(c["before"] for c in clients)
    after=sum(c["after"] for c in clients)
    exact(switch["rows"],1000+before+after)
    return dict(postgres=data["postgres"],image_sha256=data["image_sha256"],
                offline_us=loss["offline_us"],catchup_us=loss["catchup_us"],gap_bytes=loss["gap_bytes"],
                before=before,after=after,retries=sum(c["retries"] for c in clients),rows=switch["rows"],
                first_ack_us=switch["first_ack_us"],all_writers_done_us=switch["all_writers_done_us"],
                promote_us=switch["promote_us"],missing_acks=0,duplicate_rows=0)


def review(store=STORE,trust=TRUST,cli=CLI):
    results=[]
    keys=set()
    for major in MAJORS:
        signer, data, digest=verified(store,f"pg{major}.json",trust,cli)
        keys.add(signer)
        results.append(dict(validate(data,major),sha256=digest))
    check(len(keys)==1 and len(set(r["image_sha256"] for r in results))==3)
    return dict(schema="pgchangeproof.partition-review/1",admission=False,daily_profile=False,
                signer=keys.pop(),results=results)


if __name__=="__main__":
    try:
        print(json.dumps(review(),indent=2,sort_keys=True))
    except (KeyError,TypeError,ValueError,OSError,RecursionError,subprocess.SubprocessError):
        print("Invalid or incomplete VM evidence.",file=sys.stderr)
        sys.exit(3)
