"""Verify a locally run campaign against an independent key pin and export only signed evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from recovery_review import MAJORS, CLI, review, check, exact
from stress_review import read, unique
from privacy import inspect_bytes
import journal

PROFILES={"smoke":(1,1),"canary":(10,3),"daily":(1440,3)}


def export(run,profile,key_sha256,dest,cli=CLI):
    minutes,rounds=PROFILES[profile]
    check(not run.is_symlink() and run.is_dir())
    check(not dest.exists() and not dest.is_symlink())
    check(not dest.resolve().is_relative_to(run.resolve()))
    routes=["soak/set.json"]+[f"soak/pg{v}.json" for v in MAJORS]
    routes.extend(f"drills/pg{v}-r{i}.json" for v in MAJORS for i in range(1,rounds+1))
    items=["lab.pub","review.json"]+routes+[name+".sig" for name in routes]
    bound=profile=="daily" or (run/"binding.json").exists()
    journaled=bound or (run/"journal").exists()
    if bound:
        items.extend(["binding.json","binding.json.sig"])
    if journaled:
        check(not (run/"journal").is_symlink())
        items.append("journal-review.json")
        if profile=="daily" or (run/"acceptance.json").exists():
            items.append("acceptance.json")
        stride=journal.cadence(minutes)
        for end in range(stride,minutes+1,stride):
            folder=f"journal/{end:04d}"
            check(not (run/folder).is_symlink())
            items.extend(f"{folder}/{file}" for file in ["record.json","record.json.sig",
                                                           "pg16.jsonl","pg17.jsonl","pg18.jsonl"])
    for name in ("soak","drills"):
        check(not (run/name).is_symlink())
    with tempfile.TemporaryDirectory() as temp:
        work=Path(temp)
        for route in items:
            path=work/route
            path.parent.mkdir(parents=True,exist_ok=True)
            limit=4*1024**2 if route.endswith(".json") else (128*1024 if route.endswith(".jsonl") else 8192)
            raw=read(run/route,limit)
            inspect_bytes(route,raw)
            path.write_bytes(raw)
        key=work/"lab.pub"
        check(hashlib.sha256(key.read_bytes()).hexdigest()==key_sha256)
        result=review(work/"soak",work/"drills",key,cli,minutes,rounds)
        if journaled:
            digest=None
            if bound:
                digest=json.loads((work/"binding.json").read_bytes(),object_pairs_hook=unique)["binary_sha256"]
                check(isinstance(digest,str) and len(digest)==64 and all(c in "0123456789abcdef" for c in digest))
            summary,final=journal.reconcile(work,key_sha256,minutes,cli,digest)
            exact(summary,json.loads((work/"journal-review.json").read_bytes(),object_pairs_hook=unique))
            exact(result,final)
            if "acceptance.json" in items:
                exact(journal.digest((work/"acceptance.json").read_bytes()),
                      journal.recorded_engine(work/"journal",minutes)[1])
        exact(result,json.loads((work/"review.json").read_bytes(),object_pairs_hook=unique))
        check(result["daily_profile"]==(profile=="daily") and result["admission"] is False)
        with tempfile.TemporaryDirectory(dir=dest.parent) as output:
            archive=Path(output)/"verified.zip"
            with zipfile.ZipFile(archive,"x") as z:
                for name in sorted(items):
                    info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
                    info.create_system=3
                    info.external_attr=0o100644<<16
                    z.writestr(info,(work/name).read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
            with zipfile.ZipFile(archive) as z:
                check(z.namelist()==sorted(items) and z.testzip() is None)
                check(all(z.read(n)==(work/n).read_bytes() for n in items))
            digest=hashlib.sha256(archive.read_bytes()).hexdigest()
            os.link(archive,dest)
    return dict(profile=profile,daily_profile=result["daily_profile"],admission=False,
                signer=result["signer"],sha256=digest,files=len(items))


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run",type=Path,required=True)
    ap.add_argument("--profile",choices=PROFILES,default="daily")
    ap.add_argument("--key-sha256",required=True,help="Independently pinned lab.pub file digest")
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--verifier",type=Path,default=CLI)
    args=ap.parse_args()
    try:
        print(json.dumps(export(args.run,args.profile,args.key_sha256,args.out,args.verifier),sort_keys=True))
    except (OSError,ValueError,KeyError,IndexError,AttributeError,OverflowError,RecursionError,
            TypeError,zipfile.BadZipFile,subprocess.SubprocessError):
        ap.exit(3,"Campaign export blocked. Check profile, key pin, signed inputs and destination.\n")
