"""Copy an authenticated diagnostic prefix to a new private directory on separate storage."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import journal as j
from privacy import inspect_bytes


def snapshot(run,out,pin,total,previous=None,cli=j.CLI):
    j.check(run.is_dir() and not run.is_symlink())
    j.check(not out.exists() and not out.is_symlink() and not out.resolve().is_relative_to(run.resolve()))
    j.check((run/"journal").is_dir() and not (run/"journal").is_symlink())
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage=Path(tmp)/"prefix"
        stage.mkdir(mode=0o700)
        ledger=stage/"journal"
        ledger.mkdir()
        names=sorted(x.name for x in (run/"journal").iterdir() if not x.name.startswith("tmp"))
        j.check(0<len(names)<=total//j.cadence(total))
        def copy(path,limit):
            data=j.read(run/path,limit)
            inspect_bytes(str(path),data)
            (stage/path).write_bytes(data)
            j.sync(stage/path)
        copy(Path("lab.pub"),8192)
        heads=[]
        for i,name in enumerate(names,1):
            j.exact(name,f"{i*j.cadence(total):04d}")
            folder=Path("journal")/name
            j.check(not (run/folder).is_symlink())
            (stage/folder).mkdir()
            for f in ["record.json","record.json.sig","pg16.jsonl","pg17.jsonl","pg18.jsonl"]:
                copy(folder/f,128*1024)
            heads.append(j.digest((stage/folder/"record.json").read_bytes()))
            j.sync(stage/folder)
        summary=j.review(ledger,stage/"lab.pub",pin,total,cli)
        if previous is not None:
            j.check(previous in heads[:-1])
        j.sync(ledger)
        j.sync(stage)
        j.check(not out.exists() and not out.is_symlink())
        stage.rename(out)
        j.sync(out.parent)
        return summary


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--key-sha256",required=True)
    parser.add_argument("--planned",required=True,type=int,choices=[1,10,1440])
    parser.add_argument("--previous-head")
    a=parser.parse_args()
    try:
        print(json.dumps(snapshot(a.run,a.out,a.key_sha256,a.planned,a.previous_head),indent=2,sort_keys=True))
    except (KeyError,OSError,TypeError,ValueError,IndexError,RecursionError,OverflowError,subprocess.SubprocessError):
        parser.exit(3,"No verified extension. Check key, head, destination and records.\n")
