"""Check a stopped, trusted synthetic soak cluster on a disposable copy after host loss."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from soak_progress import inspect_stream
from stress_review import read, check, integer
from recovery_review import MAJORS, exact, fields, array

HERE=Path(__file__).resolve().parents[1]


def expected_hash(counts):
    """Invert the writer permutation to reconstruct every ordered counter independently."""
    inverse=pow(7919,-1,25000)
    digest=hashlib.sha256()
    for ix in range(100000):
        rounds,partial=divmod(counts[ix%4],25000)
        value=rounds+int((ix//4*inverse)%25000<partial)
        digest.update(f"{ix+1}\t{value}\tt\n".encode())
    return digest.hexdigest()


def validate(result,progress):
    fields(result,"schema postgres progress_sha256 clients recovered_clients reported_updates "
           "recovered_updates tail_updates matched_rows rows_sha256 marker_rows redo "
           "blocks_checked bad_checksums clean_stop daily_profile admission")
    exact(result["schema"],"pgchangeproof.offline-recovery/1")
    check(re.fullmatch(rf'{progress["major"]}\.[0-9]+',result["postgres"]))
    exact(result["progress_sha256"],progress["progress_sha256"])
    exact(result["clients"],progress["clients"])
    counts=result["recovered_clients"]
    array(counts,4)
    for n,prior in zip(counts,result["clients"],strict=True):
        integer(n,prior,864010)
    exact(result["reported_updates"],sum(result["clients"]))
    exact(result["recovered_updates"],sum(counts))
    exact(result["tail_updates"],sum(counts)-result["reported_updates"])
    exact(result["rows_sha256"],expected_hash(counts))
    exact([result[k] for k in ("matched_rows","marker_rows","redo","bad_checksums","clean_stop",
          "daily_profile","admission")],[100000,0,True,0,True,False,False])
    integer(result["blocks_checked"],1,2**31)


def recover(source,progress,scratch):
    check(sys.platform=="linux" and os.geteuid()!=0)
    check(source.is_dir() and not source.is_symlink() and source.stat().st_uid==os.geteuid())
    check(scratch.is_dir() and not scratch.is_symlink() and not scratch.stat().st_mode & 0o077)
    source=source.resolve()
    check(not scratch.resolve().is_relative_to(source))
    check(not any(p.is_symlink() for p in source.rglob("*")))
    check(not any((source/"pg_tblspc").iterdir()))
    check(not any((source/n).exists() for n in ("standby.signal","recovery.signal","backup_label")))
    major=progress["major"]
    check((source/"PG_VERSION").read_text().strip()==str(major))
    with tempfile.TemporaryDirectory(dir=scratch) as td:
        target=Path(td).resolve()/"copy"
        shutil.copytree(source,target)
        def call(*args,sql=b""):
            return subprocess.run(args,env={"LC_ALL":"C","PATH":os.environ["PATH"],"HOME":td},
                                  input=sql,capture_output=True,check=True,timeout=180,cwd=td)
        for tool in ("postgres","pg_controldata","pg_checksums"):
            version=call(tool,"--version").stdout.decode().split()[2]
            check(version.startswith(str(major)+"."))
        def state(name):
            data=call("pg_controldata",target).stdout.decode()
            check(re.search(r"(?m)^Database cluster state:\s+"+name+"$",data))
        state("in production")
        (target/"postmaster.pid").unlink(missing_ok=True)
        sql=(b"COPY (SELECT id,n,pad=repeat('x',180) FROM ledger ORDER BY id) TO STDOUT;\n"
             b"COPY (SELECT 'markers',count(*) FROM marker) TO STDOUT;\n")
        run=call("postgres","--single","-D",target,"-c","shared_buffers=16MB","postgres",sql=sql)
        check(b"redo starts at" in run.stderr and b"redo done at" in run.stderr)
        check(not re.search(rb"(ERROR|FATAL|PANIC):",run.stderr))
        check(b"\t0\n" in run.stdout and b"markers\t0\n" in run.stdout)
        header,stream=run.stdout.split(b"backend> ",1)
        check(version.encode() in header)
        rows=stream.split(b"backend> ",1)[0]
        values=rows.splitlines()
        check(len(values)==100000)
        counts=[0]*4
        for i,line in enumerate(values):
            key,n,ok=line.split(b"\t")
            check(int(key)==i+1 and int(n)>=0 and ok==b"t")
            counts[i%4]+=int(n)
        state("shut down")
        output=call("pg_checksums","--check","-D",target).stdout.decode()
        def stat(field):
            return int(re.search(r"(?m)^"+field+r":\s+(\d+)$",output)[1])
        result=dict(schema="pgchangeproof.offline-recovery/1",postgres=version,
                    progress_sha256=progress["progress_sha256"],clients=progress["clients"],
                    recovered_clients=counts,reported_updates=progress["reported_updates"],
                    recovered_updates=sum(counts),tail_updates=sum(counts)-progress["reported_updates"],
                    matched_rows=len(values),rows_sha256=hashlib.sha256(rows).hexdigest(),marker_rows=0,
                    redo=True,blocks_checked=stat("Blocks scanned"),bad_checksums=stat("Bad checksums"),
                    clean_stop=True,daily_profile=False,admission=False)
        validate(result,progress)
    return result


if __name__=="__main__":
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pg",type=int,required=True,choices=MAJORS)
    ap.add_argument("--progress",type=Path,required=True)
    ap.add_argument("--scratch",type=Path,required=True)
    ap.add_argument("--stopped-lab-copy",type=Path,required=True,
                    help="Trusted, quiescent PgChangeProof lab only. Never pass a live or third-party cluster.")
    args=ap.parse_args()
    try:
        trace=inspect_stream(read(args.progress,4*1024**2),args.pg)
        print(json.dumps(recover(args.stopped_lab_copy,trace,args.scratch),indent=2,sort_keys=True))
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,OSError,RecursionError,subprocess.SubprocessError):
        ap.exit(4,"Recovery or data verification failed. No valid receipt.\n")
