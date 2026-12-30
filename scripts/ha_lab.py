"""Rehearse controlled writer cutover and re-protection on disposable loopback servers."""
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
from recovery_lab import Lab, micros, tick, require, wait
from stress_review import CLI
from release_info import VERSION

PROFILES={"control":5000,"fast":250}


def configure(node,value):
    # Files belong exclusively to this temporary synthetic cluster.
    with (node.data/"postgresql.conf").open("a") as config:
        config.write(f"\nprimary_conninfo = '{value}'\n")
    if node.proc is not None:
        require(node.query("SELECT pg_reload_conf()")=="t")


def clone(lab,src,name,port,profile):
    start=tick()
    src.query("CHECKPOINT")
    lab.call(["pg_basebackup","-w","-D",name,"-X","stream","--checkpoint=fast","--no-slot"],src.port)
    peer=lab.node(name,port)
    (peer.data/"standby.signal").touch()
    conn=f"host=127.0.0.1 port={lab.ports[src.port]} user=lab passfile={lab.sock}/pgpass application_name=pcp"
    configure(peer,conn)
    peer.start([f"wal_retrieve_retry_interval={PROFILES[profile]}ms"])
    wait(lambda:streaming(src))
    require(peer.query("SELECT pg_is_in_recovery()")=="t")
    require(int(peer.query("SELECT setting FROM pg_settings WHERE name='wal_retrieve_retry_interval'"))==PROFILES[profile])
    peer.query("INSERT INTO ops VALUES(999,1)",error="25006")
    return peer,conn,micros(start)


def streaming(src):
    return src.query("SELECT count(*) FROM pg_stat_replication WHERE application_name='pcp' AND state='streaming'")=="1"


def identity(node):
    return int(node.query("SELECT system_identifier FROM pg_control_system()"))


def observe(cli,peer,source,fenced,expected):
    raw=peer.query("SELECT pg_is_in_recovery(), pg_get_wal_replay_pause_state(), "
                   "pg_last_wal_replay_lsn(),timeline_id FROM pg_control_checkpoint()").split("|")
    data=dict(source,schema="pgchangeproof.ha-snapshot/1",source_fenced=fenced,
              candidate_system_id=identity(peer),in_recovery=raw[0]=="t",replay_active=raw[1]=="not paused",
              replay_lsn=raw[2],replay_timeline=int(raw[3]))
    p=subprocess.run([cli,"ha-check","--stdin"],input=json.dumps(data).encode(),capture_output=True,timeout=10)
    require(p.returncode==int(bool(expected)))
    result=json.loads(p.stdout)
    require(result["eligible"] is (not expected) and result["reasons"]==expected and not result["admission"])
    return result["remaining_bytes"]


def boundary(node):
    return dict(source_system_id=identity(node),source_timeline=node.timeline(),
                required_lsn=node.query("SELECT pg_current_wal_flush_lsn()"))


def outage(cli,source,peer,conn):
    configure(peer,"")
    wait(lambda:not streaming(source) and peer.query("SELECT count(*) FROM pg_stat_wal_receiver")=="0")
    start=tick()
    source.query("INSERT INTO ops SELECT i,i*3 FROM generate_series(1,5000) i")
    cut=boundary(source)
    require(peer.query("SELECT count(*) FROM ops")=="0")
    gap=observe(cli,peer,cut,False,["source_not_fenced","behind_fence"])
    require(gap>0)
    isolated=micros(start)
    t=tick()
    configure(peer,conn)
    wait(lambda:streaming(source) and peer.query("SELECT count(*) FROM ops")=="5000")
    reconnect=micros(t)
    require(observe(cli,peer,cut,False,["source_not_fenced"])==0)
    return dict(gap_bytes=gap,isolated_us=isolated,catchup_us=reconnect,stale_blocked=True,
                unfenced_blocked=True,continued_writes=5000)


def check_rows(node,last):
    sql=("SELECT count(*),sum(amount),count(*) FILTER (WHERE amount<>id*3 OR id<1 OR id>"+str(last)+") FROM ops")
    require(node.query(sql)==f"{last}|{3*last*(last+1)//2}|0")


def route(lab,old,new,request):
    # libpq tries the old address first, then requires a writable target.
    ports=f"{lab.ports[old.port]},{lab.ports[new.port]}"
    dsn=f"host=127.0.0.1,127.0.0.1 port={ports} dbname=postgres target_session_attrs=read-write connect_timeout=2"
    sql=(f"INSERT INTO ops VALUES({request},{3*request}) ON CONFLICT(id) DO NOTHING RETURNING id; "
         "SELECT inet_server_port(),pg_is_in_recovery()")
    lines=lab.call(["psql","-X","-qAt","-w","-v","ON_ERROR_STOP=1","-d",dsn,"-c",sql]).stdout.decode().splitlines()
    require(lines[-1]==f"{lab.ports[new.port]}|f")
    return lines[:-1]


def cutover(cli,lab,src,peer,profile,last,first):
    check_rows(src,last)
    fence=boundary(src)
    wait(lambda:peer.query(f"SELECT pg_last_wal_replay_lsn()>='{fence['required_lsn']}'::pg_lsn")=="t")
    check_rows(peer,last)
    require(observe(cli,peer,fence,False,["source_not_fenced"])==0)
    # Leave a real uncommitted transaction open when the primary is fenced.
    cmd=["psql","-X","-qAt","-w","-v","ON_ERROR_STOP=1","-c",
         "BEGIN; INSERT INTO ops VALUES(-1,-3); SELECT pg_sleep(45); COMMIT"]
    proc=subprocess.Popen(cmd,env=dict(lab.env,PGPORT=str(lab.ports[src.port]),PGAPPNAME="pending_tx"),
                          stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        wait(lambda:src.query("SELECT count(*) FROM pg_stat_activity WHERE application_name='pending_tx' AND wait_event='PgSleep'")=="1")
        start=tick()
        src.stop("immediate")
        stop_us=micros(start)
        require(src.proc is None and proc.wait(timeout=10)!=0)
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)
    require(observe(cli,peer,fence,True,[])==0)
    t=tick()
    if profile=="control":
        peer.ctl("-w","-t","30","promote")
    else:
        require(peer.query("SELECT pg_promote(false)")=="t")
    wait(lambda:peer.query("SELECT pg_is_in_recovery()")=="f")
    promotion=micros(t)
    t=tick()
    require(route(lab,src,peer,last+1)==[str(last+1)])
    total=micros(start)
    connect_us=micros(t)
    require(route(lab,src,peer,last+1)==[])
    require(peer.timeline()==first+1)
    check_rows(peer,last+1)
    return dict(timelines=[first,first+1],fence_us=stop_us,promote_us=promotion,
                route_us=connect_us,stop_to_commit_us=total,source_stopped=True,
                remaining_bytes=0,rolled_back=True,duplicate_suppressed=True,
                rows=last+1,standby_write_rejected=True)


def trial(parent,major,profile,cli):
    with tempfile.TemporaryDirectory(dir=parent) as td,tempfile.TemporaryDirectory(dir="/tmp") as private:
        with ExitStack() as stack:
            lab=Lab(Path(td).resolve(),Path(private),stack,major)
            lab.call(["initdb","--no-locale","-E","UTF8","--data-checksums","--auth=scram-sha-256",
                      "--pwfile=initpw","-U","lab","-D","primary"])
            (lab.root/"initpw").unlink()
            src=lab.node("primary",55432)
            src.start()
            version=src.query("SHOW server_version").split()[0]
            src.query("CREATE TABLE ops(id int PRIMARY KEY,amount int NOT NULL)")
            peer,conn,setup=clone(lab,src,"standby",55433,profile)
            issue=outage(cli,src,peer,conn)
            first=cutover(cli,lab,src,peer,profile,5000,1)
            # A new copy at the original endpoint replaces the fenced data directory.
            fresh,_,rebuild=clone(lab,peer,"rebuilt",55432,profile)
            peer.query("INSERT INTO ops VALUES(5002,15006)")
            second=cutover(cli,lab,peer,fresh,profile,5002,2)
            fresh.stop()
            fresh.start()
            require(fresh.timeline()==3 and fresh.query("SELECT pg_is_in_recovery()")=="f")
            check_rows(fresh,5003)
            fresh.stop()
    return dict(postgres=version,profile=profile,retry_ms=PROFILES[profile],setup_us=setup,
                rebuild_us=rebuild,outage=issue,cutovers=[first,second],restart_verified=True,cleanup=True)


def run(args):
    require(sys.platform=="linux" and os.geteuid()!=0)
    require(args.scratch.is_dir() and not args.scratch.is_symlink() and not args.scratch.stat().st_mode & 0o077)
    version=subprocess.check_output([args.verifier,"--version"],timeout=10).strip()
    require(version==("pcp-cli "+VERSION).encode())
    trials=[]
    for i in range(args.pairs):
        for profile in (("control","fast") if i%2==0 else ("fast","control")):
            result=trial(args.scratch,args.pg,profile,args.verifier)
            trials.append(dict(result,pair=i+1))
            print(f"PG{args.pg} completed trial {len(trials)}",file=sys.stderr,flush=True)
    return dict(schema="pgchangeproof.ha/1",engine=version.split()[1].decode(),admission=False,trials=trials)


if __name__=="__main__":
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pg",type=int,choices=(16,17,18),required=True)
    ap.add_argument("--pairs",type=int,choices=range(1,13),default=4)
    ap.add_argument("--scratch",type=Path,required=True)
    ap.add_argument("--verifier",type=Path,default=CLI)
    args=ap.parse_args()
    def cancel(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,cancel)
    try:
        print(json.dumps(run(args),indent=2,sort_keys=True))
    except KeyboardInterrupt:
        ap.exit(130,"Cancelled. Discard partial output.\n")
    except (KeyError,TypeError,ValueError,IndexError,OSError,subprocess.SubprocessError):
        ap.exit(4,"HA drill failed. No valid evidence.\n")
