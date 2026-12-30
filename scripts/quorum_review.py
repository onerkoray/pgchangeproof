"""Verify synchronous quorum observations and reconcile the signed canary journal."""
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import journal
from recovery_review import ROOT,MAJORS,CLI,fields,exact,check,integer,verified

STORE=ROOT/"quorum-recordings"
CANARY=ROOT/"canary-230"
TRUST=ROOT/"keys/evidence-2.3.0.json"
PIN="ce388138729c3d8ce11b9ef8ebbd9524cb4fe7b727e491bbd40b48606a973059"


def validate(data,major):
    invariants=dict(schema="pgchangeproof.quorum/1",engine="2.3.0",topology="three-local-processes",
                    admission=False,cleanup=True,duplicate_suppressed=True,commit="remote_apply",
                    members=[2,1,0,1],restart_verified=True,rows=[1000,1001,1002,1003],
                    stale_rejected=True,sync="ANY 1",sync_wait_observed=True,timelines=[1,2],
                    unfenced_rejected=True)
    times=["one_ack_us","resume_us","stop_to_write_us","waiting_us"]
    fields(data," ".join([*invariants,*times,"postgres","stale_gap_bytes"]))
    exact({k:data[k] for k in invariants},invariants)
    check(re.fullmatch(rf"{major}\.[0-9]+",data["postgres"]))
    integer(data["stale_gap_bytes"],1,2**34)
    for k in times:
        integer(data[k],2_000_000 if k=="waiting_us" else 1,90_000_000)


def review(store=STORE,trust=TRUST,cli=CLI,run=CANARY):
    progress,report=journal.reconcile(run,PIN,10,cli)
    keys=set()
    rows=[]
    for major,server in zip(MAJORS,report["results"],strict=True):
        signer,data,sha=verified(store,f"pg{major}.json",trust,cli)
        validate(data,major)
        exact(data["postgres"],server["postgres"])
        keys.add(signer)
        rows.append(dict(data,sha256=sha))
    check(len(keys)==1 and report["signer"] not in keys)
    return dict(schema="pgchangeproof.quorum-review/1",signer=keys.pop(),admission=False,
                daily_profile=False,journal=progress,matched_samples=True,
                set_sha256=report["set_sha256"],results=rows)


if __name__=="__main__":
    try:
        print(json.dumps(review(),indent=2,sort_keys=True))
    except (KeyError,TypeError,ValueError,OSError,RecursionError,subprocess.SubprocessError):
        sys.exit("Invalid quorum or journal evidence.")
