"""Verify a fixed prefix of the daily lab. A checkpoint can never certify a day."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from recovery_review import ROOT, CLI, MAJORS, verified, check, exact, integer, drill
from soak_progress import summarize

STORE=ROOT/"diagnostics/early-220"
TRUST=ROOT/"keys/evidence-2.2.0.json"


def inspect(folder, minutes, cli=CLI):
    integer(minutes,1,1439)
    report=summarize(folder)
    exact([r["minutes"] for r in report["results"]],[minutes]*3)
    pub=folder/"lab.pub"
    signers=set()
    for major,row in zip(MAJORS,report["results"],strict=True):
        key,data,digest=verified(folder/"drills",f"pg{major}-r1.json",pub,cli)
        exact(data["engine"],"2.2.0")
        checked=drill(data,major)
        signers.add(key)
        row.update(drill_sha256=digest,postgres=checked["postgres"])
    check(len(signers)==1)
    return dict(report,schema="pgchangeproof.daily-checkpoint/1",engine="2.2.0",
                lab_pub_sha256=hashlib.sha256(pub.read_bytes()).hexdigest(),drill_signer=signers.pop())


def review(folder=STORE,trust=TRUST,cli=CLI):
    signer,record,digest=verified(folder,"checkpoint.json",trust,cli)
    exact(inspect(folder,record["common_minutes"],cli),record)
    return dict(record,signer=signer,sha256=digest)


if __name__=="__main__":
    try:
        print(json.dumps(review(),indent=2,sort_keys=True))
    except (TypeError,ValueError,KeyError,OSError,IndexError,RecursionError,subprocess.SubprocessError):
        print("Checkpoint rejected.",file=sys.stderr)
        sys.exit(3)
