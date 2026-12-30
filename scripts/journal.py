"""Write signed, bounded, append-only observations without granting daily qualification."""
from pathlib import Path
import hashlib
import json
import os
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from release_info import VERSION, JOURNAL_ENGINES
from recovery_review import MAJORS, check, exact, integer, verified, CLI
from soak_progress import inspect_stream
from stress_review import read, unique

ZERO="0"*64


def digest(value):
    return hashlib.sha256(value).hexdigest()


def sync(path):
    fd=os.open(path,os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def frame(raw, start, end, parent, pin, total, engine=VERSION, criteria=None):
    rows=[]
    for major in MAJORS:
        prefix=b"".join(raw[major].splitlines(keepends=True)[:end])
        sample=inspect_stream(prefix,major)
        exact(sample["minutes"],end)
        rows.append(sample)
    # Commit to the acceptance criteria in the first signed interval, before results exist.
    extra={} if engine=="2.3.0" else {"criteria_sha256":criteria}
    return dict(extra,schema="pgchangeproof.progress-journal/1",engine=engine,
                admission=False,daily_profile=False,reconciled=False,
                start=start,end=end,planned=total,previous_sha256=parent,
                campaign_key_sha256=pin,results=rows)


def cadence(total):
    return {1:1,10:2,1440:15}[total]


class Writer:
    def __init__(self,out,planned,sign,criteria):
        self.criteria=criteria
        self.root=out/"journal"
        self.root.mkdir(mode=0o700)
        self.total=planned
        self.pin=digest((out/"lab.pub").read_bytes())
        self.sign=sign
        self.last=0
        self.head=ZERO

    def advance(self,logs,minutes):
        limit=min(minutes)
        stride=cadence(self.total)
        while self.last+stride<=limit:
            end=self.last+stride
            check(end<=self.total)
            data={v:read(logs[v],4*1024**2) for v in MAJORS}
            record=frame(data,self.last+1,end,self.head,self.pin,self.total,criteria=self.criteria)
            name=f"{end:04d}"
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                stage=Path(tmp)/"ready"
                stage.mkdir()
                for v in MAJORS:
                    part=stage/f"pg{v}.jsonl"
                    part.write_bytes(b"".join(data[v].splitlines(keepends=True)[self.last:end]))
                    sync(part)
                manifest=stage/"record.json"
                manifest.write_bytes((json.dumps(record,sort_keys=True,indent=2)+"\n").encode())
                self.sign(manifest)
                sync(manifest)
                sync(stage/"record.json.sig")
                sync(stage)
                head=digest(manifest.read_bytes())
                dest=self.root/name
                check(not dest.exists() and not dest.is_symlink())
                stage.rename(dest)
                sync(self.root)
            self.last=end
            self.head=head


def recorded_engine(root,total):
    """Read the claimed engine once. Every record must then reproduce it exactly."""
    first=json.loads(read(root/f"{cadence(total):04d}"/"record.json",128*1024),object_pairs_hook=unique)
    check(first["engine"] in JOURNAL_ENGINES)
    criteria=first.get("criteria_sha256")
    check(first["engine"]=="2.3.0" or isinstance(criteria,str) and len(criteria)==64)
    return first["engine"],criteria


def review(root,trust,pin,total,cli=CLI,expected_head=None):
    check(root.is_dir() and not root.is_symlink())
    exact(digest(read(trust,8192)),pin)
    stride=cadence(total)
    engine,criteria=recorded_engine(root,total)
    streams={v:b"" for v in MAJORS}
    previous=ZERO
    count=0
    signers=set()
    for entry in sorted(root.iterdir()):
        if entry.name.startswith("tmp") and entry.is_dir() and not entry.is_symlink():
            continue
        last=count+stride
        check(last<=total and entry.name==f"{last:04d}" and entry.is_dir() and not entry.is_symlink())
        exact(sorted(x.name for x in entry.iterdir()),["pg16.jsonl","pg17.jsonl","pg18.jsonl","record.json","record.json.sig"])
        signer,record,head=verified(entry,"record.json",trust,cli)
        signers.add(signer)
        for v in MAJORS:
            block=read(entry/f"pg{v}.jsonl",128*1024)
            check(block.endswith(b"\n") and block.count(b"\n")==stride)
            streams[v]+=block
        exact(frame(streams,count+1,last,previous,pin,total,engine,criteria),record)
        previous=head
        count=last
    check(count>0 and len(signers)==1)
    if expected_head is not None:
        exact(previous,expected_head)
    return dict(schema="pgchangeproof.journal-review/1",signer=signers.pop(),planned=total,
                common_minutes=count,head_sha256=previous,results=record["results"],
                admission=False,daily_profile=False,reconciled=False)


def bind(total,pin,binary,head,receipt,engine=VERSION):
    return dict(schema="pgchangeproof.campaign-binding/1",engine=engine,
                minutes=total,key_sha256=pin,binary_sha256=binary,
                journal_head_sha256=head,set_sha256=receipt,admission=False)


def reconcile(run,pin,total,cli=CLI,binary=None,head=None):
    """Require a complete, same-signer stream and compare each minute to the final result."""
    from recovery_review import review as recovery
    check(run.is_dir() and not run.is_symlink())
    for sub in ("soak","drills"):
        check((run/sub).is_dir() and not (run/sub).is_symlink())
    key=read(run/"lab.pub",8192)
    exact(json.loads(key)["schema"],"pgchangeproof.public-key/1")
    exact(digest(key),pin)
    with tempfile.TemporaryDirectory() as td:
        trust=Path(td)/"lab.pub"
        trust.write_bytes(key)
        progress=review(run/"journal",trust,pin,total,cli,head)
        exact(progress["common_minutes"],total)
        engine,_=recorded_engine(run/"journal",total)
        final=recovery(run/"soak",run/"drills",trust,cli,total,1 if total==1 else 3)
        exact(progress["signer"],final["signer"])
        for v,row in zip(MAJORS,final["results"],strict=True):
            signer,raw,sha=verified(run/"soak",f"pg{v}.json",trust,cli)
            exact(sha,row["sha256"])
            exact(raw["engine"],engine)
            blocks=[read(run/"journal"/f"{end:04d}"/f"pg{v}.jsonl",128*1024)
                    for end in range(cadence(total),total+1,cadence(total))]
            exact(digest(b"".join(blocks)),progress["results"][v-16]["progress_sha256"])
            exact([json.loads(line)["sample"] for line in b"".join(blocks).splitlines()],raw["samples"])
        if binary is not None:
            signer,doc,_=verified(run,"binding.json",trust,cli)
            exact(signer,final["signer"])
            exact(doc,bind(total,pin,binary,progress["head_sha256"],final["set_sha256"],engine))
        return progress,final


if __name__=="__main__":
    import argparse
    import subprocess
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",required=True,type=Path)
    parser.add_argument("--key-sha256",required=True)
    parser.add_argument("--planned",required=True,type=int,choices=[1,10,1440])
    parser.add_argument("--expected-head")
    a=parser.parse_args()
    try:
        print(json.dumps(review(a.run/"journal",a.run/"lab.pub",a.key_sha256,a.planned,
                                expected_head=a.expected_head),indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,IndexError,RecursionError,OverflowError,subprocess.SubprocessError):
        parser.exit(3,"Invalid journal, key or checkpoint.\n")
