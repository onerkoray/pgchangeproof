"""Verify signed post-interruption receipts and reproduce the expected row hashes."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from recovery_review import MAJORS, TRUST, CLI, ROOT, verified, drill, check, exact
from offline_recovery import validate
from soak_progress import summarize

STORE=ROOT/"diagnostics/interrupted-2"


def review(store=STORE,cli=CLI):
    logs=summarize(store)
    exact(logs["common_minutes"],83)
    identities=set()
    rows=[]
    for major,trace in zip(MAJORS,logs["results"],strict=True):
        exact(trace["minutes"],83)
        signer,receipt,digest=verified(store,f"recovery-{major}.json",TRUST,cli)
        validate(receipt,trace)
        peer,record,pin=verified(store/"drills",f"pg{major}-r1.json",TRUST,cli)
        trial=drill(record,major)
        exact(trial["postgres"],receipt["postgres"])
        identities.update((signer,peer))
        rows.append(dict(receipt,sha256=digest,drill_sha256=pin))
    check(len(identities)==1)
    return dict(schema="pgchangeproof.interruption-review/1",signer=identities.pop(),results=rows,
                minutes=83,admission=False,daily_profile=False)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.parse_args()
    try:
        print(json.dumps(review(),indent=2,sort_keys=True))
    except (ValueError,TypeError,KeyError,AttributeError,IndexError,RecursionError,OSError,
            OverflowError,subprocess.SubprocessError):
        ap.exit(3,"Invalid or untrusted post-interruption records.\n")
