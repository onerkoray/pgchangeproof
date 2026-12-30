"""Alternate WAL retry settings on fresh local standby pairs and time fenced promotion."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from recovery_lab import Lab, wait, require, tick, micros


def trial(parent,major,retry):
    with tempfile.TemporaryDirectory(dir=parent) as td, tempfile.TemporaryDirectory(dir="/tmp") as private:
        with ExitStack() as stack:
            lab=Lab(Path(td).resolve(),Path(private),stack,major)
            lab.call(["initdb","--no-locale","-E","UTF8","--data-checksums","--auth=scram-sha-256",
                      "--pwfile=initpw","-U","lab","-D","primary"])
            (lab.root/"initpw").unlink()
            primary=lab.node("primary",55432)
            primary.start()
            version=primary.query("SHOW server_version").split()[0]
            primary.query("CREATE TABLE marks(id integer PRIMARY KEY)")
            lab.call(["pg_basebackup","-w","-D","replica","-X","stream","--checkpoint=fast","--no-slot"])
            (lab.root/"replica"/"standby.signal").touch()
            replica=lab.node("replica",55433)
            replica.start([f"primary_conninfo=host=127.0.0.1 port={lab.ports[55432]} user=lab passfile={lab.sock}/pgpass",
                           f"wal_retrieve_retry_interval={retry}ms"])
            wait(lambda:primary.query("SELECT count(*) FROM pg_stat_replication WHERE state='streaming'")=="1")
            actual=int(replica.query("SELECT setting FROM pg_settings WHERE name='wal_retrieve_retry_interval' AND unit='ms'"))
            require(actual==retry and replica.query("SELECT pg_is_in_recovery()")=="t")
            primary.query("INSERT INTO marks VALUES(1)")
            wait(lambda:replica.query("SELECT count(*) FROM marks WHERE id=1")=="1")
            first=tick()
            primary.stop("immediate")
            fence=micros(first)
            start=tick()
            replica.ctl("-w","-t","30","promote")
            wait(lambda:replica.query("SELECT pg_is_in_recovery()")=="f")
            promotion=micros(start)
            replica.query("INSERT INTO marks VALUES(2)")
            total=micros(first)
            require(replica.timeline()==2 and replica.query("SELECT id FROM marks ORDER BY id")=="1\n2")
            replica.stop()
    return dict(postgres=version,retry_ms=actual,fence_us=fence,promotion_us=promotion,
                through_write_us=total,timeline=2,markers=[1,2])


def run(scratch,major,pairs):
    require(sys.platform.startswith("linux") and os.geteuid()!=0)
    require(scratch.is_dir() and not scratch.is_symlink() and not scratch.stat().st_mode & 0o077)
    results=[]
    for i in range(pairs):
        for value in ((5000,250) if i%2==0 else (250,5000)):
            results.append(dict(trial(scratch,major,value),pair=i+1))
            print(f"Completed trial {len(results)}",file=sys.stderr,flush=True)
    return dict(schema="pgchangeproof.promotion-probe/1",admission=False,results=results)


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg",type=int,required=True,choices=(16,17,18))
    parser.add_argument("--pairs",type=int,default=6,choices=range(1,13))
    parser.add_argument("--scratch",type=Path,required=True)
    args=parser.parse_args()
    def cancel(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,cancel)
    try:
        print(json.dumps(run(args.scratch,args.pg,args.pairs),indent=2,sort_keys=True))
    except KeyboardInterrupt:
        parser.exit(130,"Cancelled. Discard partial results.\n")
    except (ValueError,IndexError,OSError,subprocess.SubprocessError):
        parser.exit(4,"Promotion experiment failed. Discard partial results.\n")
