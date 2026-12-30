"""Run a fresh local three-major campaign with disposable lab signing credentials."""
from contextlib import ExitStack
import argparse
import json
import hashlib
import shutil
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import journal
from release_info import VERSION
from recovery_review import CLI, MAJORS, collect, binding, review, check

CRITERIA = ROOT/"ops/acceptance.json"


def stop(worker):
    if worker.poll() is None:
        worker.send_signal(signal.SIGINT)
        worker.wait(timeout=100)


def emit(path, record):
    with path.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(record,out,sort_keys=True,indent=2)
        out.write("\n")


def publish(path,record):
    """Make complete status transitions visible without exposing partially written JSON."""
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
        json.dump(record,f,sort_keys=True,indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,path)
    fd=os.open(path.parent,os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def clock_offsets():
    """Suspension moves the boot clock. A paused virtual machine also moves the wall clock."""
    now=time.monotonic()
    return time.clock_gettime(time.CLOCK_BOOTTIME)-now,time.time()-now


def continuous(before,after):
    return abs(after[0]-before[0])<1 and abs(after[1]-before[1])<5


def validate_host(args):
    check(sys.platform.startswith("linux") and os.geteuid()!=0)
    out=args.output.resolve()
    check(not out.is_relative_to(ROOT) and not out.exists() and not args.output.is_symlink())
    check(shutil.disk_usage(out.parent).free>=1024**3)
    check(os.access(out.parent,os.W_OK))
    kind=subprocess.check_output(["stat","-f","-c","%T",out.parent],timeout=5).strip()
    check(kind in (b"ext2/ext3",b"xfs",b"btrfs",b"zfs"))
    cli=args.verifier.resolve(strict=True)
    check(subprocess.check_output([cli,"--version"],timeout=5).decode().split()[-1]==VERSION)
    params={}
    for major in MAJORS:
        folder=getattr(args,f"pg{major}").resolve(strict=True)
        env=dict(os.environ,PATH=str(folder)+os.pathsep+os.environ["PATH"])
        versions=set()
        for tool in ("postgres","initdb","psql","pg_ctl","pg_basebackup","pg_verifybackup",
                     "pg_waldump","pg_dump","pg_restore"):
            check(os.access(folder/tool,os.X_OK))
            result=subprocess.check_output([folder/tool,"--version"],env=env,timeout=10)
            versions.add(result.decode().split()[2])
        check(len(versions)==1 and versions.pop().startswith(str(major)+"."))
        params[major]=env
    return out,cli,params


def run(args):
    out,cli,params=validate_host(args)
    if args.check_only:
        print("Host preflight passed for PostgreSQL 16, 17 and 18.")
        return
    minutes, checkpoints = {"smoke": (1,[0]), "canary": (10,[0,4,8]),
                            "daily": (1440,[1,720,1425])}[args.profile]
    out.mkdir(mode=0o700)
    status=dict(schema="pgchangeproof.campaign-status/1",state="starting",profile=args.profile,
                planned_minutes=minutes,minutes=[0,0,0],signed_drills=0,elapsed_seconds=0)
    start=time.monotonic()
    offset=clock_offsets()
    logs={v:out/f"progress-{v}.jsonl" for v in MAJORS}

    def update(state):
        status.update(state=state,elapsed_seconds=int(time.monotonic()-start),
                      minutes=[p.read_bytes().count(b"\n") if p.is_file() else 0 for p in logs.values()])
        publish(out/"status.json",status)

    try:
        update("starting")
        result=execute(out,cli,params,minutes,checkpoints,status,update,offset,logs)
        check(continuous(offset,clock_offsets()))
        publish(out/"review.json",result)
        update("reviewed")
    except BaseException as err:
        update("cancelled" if isinstance(err,KeyboardInterrupt) else "failed")
        raise


def execute(out,cli,params,minutes,checkpoints,status,update,offset,logs):
    binary=journal.digest(cli.read_bytes())
    store, drills, trust = out/"soak", out/"drills", out/"lab.pub"
    store.mkdir()
    drills.mkdir()
    with tempfile.TemporaryDirectory(dir=out) as td, tempfile.TemporaryDirectory(dir="/tmp") as keys, ExitStack() as stack:
        scratch=Path(td)
        private=Path(keys)/"lab.key"
        def command(*items):
            subprocess.run([cli,*items],stdout=subprocess.DEVNULL,check=True,timeout=60)
        command("keygen","--secret",private,"--public",trust,"--label","disposable-lab")

        def sign(path):
            command("sign","--key",private,"--file",path,"--out",str(path)+".sig")

        status["key_file_sha256"]=hashlib.sha256(trust.read_bytes()).hexdigest()
        criteria=CRITERIA.read_bytes()
        (out/"acceptance.json").write_bytes(criteria)
        ledger=journal.Writer(out,minutes,sign,journal.digest(criteria))
        procs={}
        for major in MAJORS:
            folder=scratch/str(major)
            folder.mkdir(mode=0o700)
            dst=stack.enter_context((store/f"pg{major}.json").open("xb"))
            log=stack.enter_context(logs[major].open("xb"))
            worker=subprocess.Popen([cli,"soak","--pg",str(major),"--minutes",str(minutes),
                                     "--scratch",folder],stdout=dst,stderr=log,env=params[major],start_new_session=True)
            stack.callback(stop,worker)
            procs[major]=worker

        deadline=time.monotonic()+minutes*60+600
        def tick(state):
            check(time.monotonic()<deadline and continuous(offset,clock_offsets()))
            update(state)
            ledger.advance(logs,status["minutes"])
            status.update(journal_minutes=ledger.last,journal_head_sha256=ledger.head)
            check(max(status["minutes"])-min(status["minutes"])<=1)
            status_seconds=status["elapsed_seconds"]
            check(status_seconds<=min(status["minutes"])*60+240)

        for index,target in enumerate(checkpoints,1):
            while True:
                tick("running")
                check(all(p.poll() is None for p in procs.values()))
                if min(status["minutes"])>=target:
                    break
                time.sleep(10)
            for major in MAJORS:
                path=drills/f"pg{major}-r{index}.json"
                tick("drilling")
                with path.open("xb") as f:
                    proc=subprocess.Popen([sys.executable,"-I",ROOT/"scripts/recovery_lab.py",
                          "--pg",str(major),"--scratch",scratch],env=params[major],stdout=f,start_new_session=True)
                    try:
                        check(proc.wait(timeout=180)==0)
                    finally:
                        stop(proc)
                sign(path)
                status["signed_drills"]+=1
                print(f"PG{major} drill {index} finished",file=sys.stderr,flush=True)
        last_update=0.0
        while any(p.poll() is None for p in procs.values()):
            check(time.monotonic()<deadline and all(p.poll() in (None,0) for p in procs.values()))
            if time.monotonic()-last_update>=10:
                tick("running")
                last_update=time.monotonic()
            time.sleep(2)
        for major,worker in procs.items():
            check(worker.wait()==0)
            sign(store/f"pg{major}.json")
        tick("verifying")
        summary=journal.review(out/"journal",trust,status["key_file_sha256"],minutes,cli,ledger.head)
        check(summary["common_minutes"]==minutes)
        emit(out/"journal-review.json",summary)
        args=(store,drills,trust,cli,minutes,len(checkpoints))
        rows,_=collect(*args)
        emit(store/"set.json",binding(rows,minutes,len(checkpoints)))
        sign(store/"set.json")
        result=review(*args)
        check(journal.digest(cli.read_bytes())==binary)
        emit(out/"binding.json",journal.bind(minutes,ledger.pin,binary,ledger.head,result["set_sha256"]))
        sign(out/"binding.json")
        journal.reconcile(out,ledger.pin,minutes,cli,binary,ledger.head)
    return result


if __name__=="__main__":
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    for v in MAJORS:
        ap.add_argument(f"--pg{v}",required=True,type=Path,help="Matching PostgreSQL bin directory")
    ap.add_argument("--profile",choices=("smoke","canary","daily"),required=True)
    ap.add_argument("--check-only",action="store_true",help="Verify tools and storage without starting a campaign")
    ap.add_argument("--output",required=True,type=Path,help="New path on a private disk outside the repository")
    ap.add_argument("--verifier",type=Path,default=CLI)
    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupt)
    try:
        run(ap.parse_args())
    except KeyboardInterrupt:
        ap.exit(130,"Cancelled. Only signed checkpoints can be inspected. Start a new run.\n")
    except (OSError,ValueError,KeyError,IndexError,subprocess.SubprocessError):
        ap.exit(4,"Campaign failed. Check binary versions, storage and private directory permissions.\n")
