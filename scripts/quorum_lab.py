"""Exercise PostgreSQL synchronous commit with two disposable local standbys."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from recovery_lab import Lab, tick, micros, require, wait
from ha_lab import configure, observe, boundary
from stress_review import CLI
from release_info import VERSION

STANDBY = ["wal_retrieve_retry_interval=250ms"]


def replica(lab, source, name, port):
    lab.call(["pg_basebackup","-w","-D",name,"-X","stream","--checkpoint=fast","--no-slot"],source.port)
    node=lab.node(name,port)
    (node.data/"standby.signal").touch()
    configure(node, f"host=127.0.0.1 port={lab.ports[source.port]} user=lab passfile={lab.sock}/pgpass application_name={name}")
    node.start(STANDBY)
    require(node.query("SELECT pg_is_in_recovery()")=="t")
    return node


def pending(node):
    return node.query("SELECT count(*) FROM pg_stat_activity WHERE application_name='waiting_commit' "
                      "AND wait_event='SyncRep'")=="1"


def members(node, n):
    return node.query("SELECT count(*) FROM pg_stat_replication WHERE state='streaming' AND sync_state='quorum'")==str(n)


def count(node):
    return int(node.query("SELECT count(*) FROM ledger"))


def exercise(lab,cli):
    lab.call(["initdb","--no-locale","-E","UTF8","-U","lab","--data-checksums",
              "--auth=scram-sha-256","--pwfile=initpw","-D","primary"])
    (lab.root/"initpw").unlink()
    src=lab.node("primary",55432)
    src.start(["synchronous_commit=remote_apply"])
    version=src.query("SHOW server_version").split()[0]
    src.query("CREATE TABLE ledger (id int PRIMARY KEY, value int NOT NULL)")
    east=replica(lab,src,"east",55433)
    west=replica(lab,src,"west",55434)
    src.query("ALTER SYSTEM SET synchronous_standby_names='ANY 1 (east,west)'")
    src.query("SELECT pg_reload_conf()")
    wait(lambda:members(src,2))
    require(src.query("SHOW synchronous_commit")=="remote_apply")
    src.query("INSERT INTO ledger SELECT i,7*i FROM generate_series(1,1000) i")
    wait(lambda:count(east)==count(west)==1000)
    east.stop()
    wait(lambda:members(src,1))
    start=tick()
    src.query("INSERT INTO ledger VALUES (1001,7007)")
    one_us=micros(start)
    require(count(west)==1001)
    west.stop()
    wait(lambda:members(src,0))
    cmd=["psql","-XAtqw","-v","ON_ERROR_STOP=1","-c","INSERT INTO ledger VALUES (1002,7014) RETURNING id"]
    env=dict(lab.env,PGPORT=str(lab.ports[src.port]),PGAPPNAME="waiting_commit")
    with subprocess.Popen(cmd,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
        try:
            wait(lambda:pending(src))
            start=tick()
            time.sleep(2)
            require(proc.poll() is None and pending(src))
            observed=micros(start)
            t=tick()
            west.start(STANDBY)
            result,_=proc.communicate(timeout=35)
            resumed=micros(t)
            require(proc.returncode==0 and result.strip()==b"1002")
        finally:
            if proc.poll() is None:
                proc.kill()
    require(count(west)==1002)
    wait(lambda:members(src,1))
    # Keep the second replica at an older position until its role is checked.
    configure(east,"")
    east.start(STANDBY)
    require(count(east)==1000)
    fence=boundary(src)
    stale=observe(cli,east,fence,False,["source_not_fenced","behind_fence"])
    require(stale>0)
    wait(lambda:west.query(f"SELECT pg_last_wal_replay_lsn()>='{fence['required_lsn']}'::pg_lsn")=="t")
    require(observe(cli,west,fence,False,["source_not_fenced"])==0)
    # The controller never promotes solely because PostgreSQL confirmed a commit.
    start=tick()
    src.stop("immediate")
    require(src.proc is None)
    require(observe(cli,east,fence,True,["behind_fence"])>0)
    require(observe(cli,west,fence,True,[])==0)
    east.stop()
    require(west.query("SELECT pg_promote(false)")=="t")
    wait(lambda:west.query("SELECT pg_is_in_recovery()")=="f")
    west.query("INSERT INTO ledger VALUES(1003,7021)")
    cutover=micros(start)
    require(west.query("INSERT INTO ledger VALUES(1002,7014) ON CONFLICT DO NOTHING RETURNING id")=="")
    west.stop()
    west.start()
    require(west.timeline()==2)
    require(west.query("SELECT count(*),min(id),max(id),count(*) FILTER (WHERE value<>id*7) FROM ledger")
            =="1003|1|1003|0")
    west.stop()
    return dict(schema="pgchangeproof.quorum/1",engine=VERSION,postgres=version,admission=False,
                topology="three-local-processes",members=[2,1,0,1],sync="ANY 1",commit="remote_apply",
                rows=[1000,1001,1002,1003],one_ack_us=one_us,waiting_us=observed,resume_us=resumed,
                stop_to_write_us=cutover,stale_gap_bytes=stale,stale_rejected=True,unfenced_rejected=True,
                sync_wait_observed=True,duplicate_suppressed=True,timelines=[1,2],restart_verified=True)


def run(args):
    require(sys.platform=="linux" and os.geteuid()!=0)
    require(args.scratch.is_dir() and not args.scratch.is_symlink() and not args.scratch.stat().st_mode & 0o077)
    require(subprocess.check_output([args.verifier,"--version"],timeout=10).strip()==("pcp-cli "+VERSION).encode())
    with tempfile.TemporaryDirectory(dir=args.scratch) as td,tempfile.TemporaryDirectory(dir="/tmp") as sock:
        with ExitStack() as stack:
            lab=Lab(Path(td).resolve(),Path(sock),stack,args.pg)
            record=exercise(lab,args.verifier)
    require(not Path(td).exists() and not Path(sock).exists())
    return dict(record,cleanup=True)


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg",type=int,required=True,choices=[16,17,18])
    parser.add_argument("--verifier",type=Path,default=CLI)
    parser.add_argument("--scratch",type=Path,required=True)
    def cancel(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,cancel)
    try:
        print(json.dumps(run(parser.parse_args()),sort_keys=True,indent=2))
    except KeyboardInterrupt:
        parser.exit(130,"Cancelled. Discard the partial run.\n")
    except (ValueError,KeyError,OSError,subprocess.SubprocessError):
        parser.exit(4,"Quorum test incomplete. No valid evidence.\n")
