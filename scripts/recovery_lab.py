"""Physical and logical recovery drills for disposable local PostgreSQL servers."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import secrets
import socket
import signal
import sys
import subprocess
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from release_info import VERSION

ROWS = 50000
TOOLS = ("postgres","initdb","pg_ctl","psql","pg_basebackup","pg_verifybackup",
         "pg_dump","pg_restore","pg_waldump")


def require(condition):
    if not condition:
        raise ValueError("Lab invariant failed")


def tick():
    return time.monotonic_ns()


def micros(start):
    return max(1,(tick()-start)//1000)


def wait(test, seconds=30):
    end = tick()+seconds*10**9
    while not test():
        require(tick()<end)
        time.sleep(.04)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Lab:
    def __init__(self,root,sock,stack,major):
        self.root,self.sock,self.stack,self.major = root,sock,stack,major
        with ExitStack() as held:
            self.ports = {}
            for key in range(55432,55436):
                s=held.enter_context(socket.socket())
                s.bind(("127.0.0.1",0))
                self.ports[key]=s.getsockname()[1]
        password = secrets.token_hex(32)
        (root/"initpw").write_text(password)
        password_file=sock/"pgpass"
        password_file.write_text("".join(f"127.0.0.1:{port}:*:lab:{password}\n" for port in self.ports.values()))
        password_file.chmod(0o600)
        self.env = dict(PATH=os.environ["PATH"],LC_ALL="C",PGUSER="lab",
                        PGHOST="127.0.0.1",PGPASSFILE=str(password_file),PGCONNECT_TIMEOUT="3",PGDATABASE="postgres",
                        PGSSLMODE="disable",PGTZ="UTC",HOME=str(sock))
        self.nodes = {}
        for tool in TOOLS:
            version = self.call([tool,"--version"]).stdout.decode().split()
            require(version[2].startswith(str(major)+"."))

    def call(self,cmd,port=55432,allow=False):
        result = subprocess.run(cmd,stdin=subprocess.DEVNULL,capture_output=True,timeout=90,
                                cwd=self.root,env=dict(self.env,PGPORT=str(self.ports[port])))
        require(allow or result.returncode==0)
        return result

    def clone(self,name):
        dest=self.root/name
        shutil.copytree(self.root/"base",dest)
        return dest

    def node(self,name,port):
        node=Node(self,name,port)
        self.nodes[name]=node
        self.stack.callback(node.close)
        return node


class Node:
    def __init__(self,lab,name,port):
        self.lab,self.name,self.port=lab,name,port
        self.data = lab.root/name
        self.proc = None
        self.log = lab.root/(name+".txt")

    def query(self,sql,database="postgres",error=None):
        r=self.lab.call(["psql","-X","-qAt","-w","-v","ON_ERROR_STOP=1","-v",
                         "VERBOSITY=verbose","-d",database,"-c",sql],self.port,allow=bool(error))
        if error:
            require(r.returncode!=0 and error.encode() in r.stderr)
        return r.stdout.decode().strip()

    def query_ready(self):
        require(self.proc.poll() is None)
        r=self.lab.call(["psql","-X","-qAt","-w","-c","SHOW data_directory"],self.port,allow=True)
        if r.returncode:
            return False
        require(Path(r.stdout.decode().strip()).resolve()==self.data.resolve())
        return True

    def start(self,settings=(),negative=False):
        require(self.proc is None)
        args=["postgres","-D",str(self.data),"-k","","-h","127.0.0.1","-p",str(self.lab.ports[self.port])]
        for s in ("fsync=on","full_page_writes=on","synchronous_commit=on","wal_level=replica",
                  "shared_buffers=16MB","max_connections=16","max_wal_senders=6","max_replication_slots=6",
                  "hot_standby=on","jit=off","archive_mode=off","statement_timeout=30s",
                  "max_wal_size=96MB","min_wal_size=32MB","log_min_error_statement=panic",*settings):
            args+=["-c",s]
        with self.log.open("wb") as log:
            self.proc=subprocess.Popen(args,cwd=self.lab.root,stdout=log,stderr=log,
                                       stdin=subprocess.DEVNULL,env=self.lab.env)
        if negative:
            wait(lambda:self.proc.poll() is not None)
            require(self.proc.returncode!=0)
            require("recovery ended before configured recovery target was reached" in self.log.read_text())
            self.proc=None
            return
        wait(self.query_ready)
        require(self.query("SHOW data_checksums")=="on")

    def ctl(self,*args):
        require(self.proc is not None and self.proc.poll() is None)
        require(int((self.data/"postmaster.pid").read_text().splitlines()[0])==self.proc.pid)
        self.lab.call(["pg_ctl","-D",str(self.data),*args])

    def stop(self,mode="fast"):
        self.ctl("-m",mode,"-W","stop")
        result=self.proc.wait(timeout=35)
        require(result==0 or (mode=="immediate" and result==2))
        if mode=="immediate":
            require("received immediate shutdown request" in self.log.read_text())
        self.proc=None

    def close(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.stop()
            finally:
                if self.proc and self.proc.poll() is None:
                    self.proc.kill()
                    self.proc.wait()

    def state(self,database="postgres"):
        data=self.query("COPY (SELECT id,n,pad FROM ledger ORDER BY id) TO STDOUT",database)
        require(len(data.splitlines())==ROWS)
        marks=self.query("SELECT id FROM marks ORDER BY id",database)
        total=int(self.query("SELECT sum(n) FROM ledger",database))
        return dict(rows=ROWS,sha256=digest(data.encode()),markers=list(map(int,marks.splitlines())),total=total)

    def timeline(self):
        return int(self.query("SELECT left(pg_walfile_name(pg_current_wal_lsn()),8)"),16)


def backup(lab,primary):
    initial=primary.state()
    require(initial["markers"]==[1] and initial["total"]==0)
    start=tick()
    lab.call(["pg_basebackup","-w","-D","base","-X","stream","--checkpoint=fast",
              "--manifest-checksums=SHA256","--no-slot"])
    physical_us=micros(start)
    manifest=lab.root/"base/backup_manifest"
    pin=digest(manifest.read_bytes())
    verify=["pg_verifybackup", "base"]
    lab.call(verify)
    # Negative control on a separate copy. Never modify the verified source.
    damaged=lab.clone("damaged")
    (damaged/"PG_VERSION").write_bytes(b"")
    failure=lab.call(["pg_verifybackup","damaged"],allow=True)
    require(failure.returncode!=0 and b"PG_VERSION" in failure.stderr)
    shutil.rmtree(damaged)
    lab.call(verify)
    start=tick()
    lab.clone("physical")
    node=lab.node("physical",55434)
    node.start()
    require(node.query("SELECT pg_is_in_recovery()")=="f")
    physical_restore_us=micros(start)
    restored=node.state()
    require(restored==initial)
    node.stop()
    shutil.rmtree(node.data)
    start=tick()
    lab.call(["pg_dump","-w","-Fc","-f","logical.dump","postgres"])
    dump_us=micros(start)
    primary.query("CREATE DATABASE recovered TEMPLATE template0")
    start=tick()
    lab.call(["pg_restore","--exit-on-error","--single-transaction","-w","-d","recovered","logical.dump"])
    logical_us=micros(start)
    logical=primary.state("recovered")
    require(logical==initial)
    return dict(initial=initial,physical=restored,logical=logical,manifest_sha256=pin,
                dump_sha256=digest((lab.root/"logical.dump").read_bytes()),verified=True,
                damaged_copy_rejected=True,base_backup_us=physical_us,physical_ready_us=physical_restore_us,
                dump_us=dump_us,logical_restore_us=logical_us)


def standby(lab,primary):
    clone=lab.clone("replica")
    (clone/"standby.signal").touch()
    replica=lab.node("replica",55433)
    replica.start([f"primary_conninfo=host=127.0.0.1 port={lab.ports[primary.port]} user=lab passfile={lab.sock}/pgpass application_name=pcp"])
    wait(lambda:primary.query("SELECT count(*) FROM pg_stat_replication WHERE application_name='pcp' AND state='streaming'")=="1")
    require(replica.query("SELECT pg_is_in_recovery()")=="t")
    replica.query("INSERT INTO marks VALUES(999)",error="25006")
    return replica


def lag(primary,replica):
    require(replica.state()==primary.state())
    replica.query("SELECT pg_wal_replay_pause()")
    wait(lambda:replica.query("SELECT pg_get_wal_replay_pause_state()")=="paused")
    paused=tick()
    primary.query("BEGIN; UPDATE ledger SET n=n+1 WHERE id<=5000; INSERT INTO marks VALUES(2); COMMIT")
    cut=primary.state()
    require(cut["markers"]==[1,2] and cut["total"]==5000)
    primary.query("SELECT pg_create_restore_point('pcp_before_change')")
    instant=primary.query("SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD HH24:MI:SS.US')").strip()
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}",instant))
    time.sleep(.2)
    primary.query("BEGIN; UPDATE ledger SET n=n+2 WHERE id>5000 AND id<=15000; INSERT INTO marks VALUES(3); COMMIT")
    final=primary.state()
    require(final["markers"]==[1,2,3] and final["total"]==25000)
    fence=primary.query("SELECT pg_current_wal_flush_lsn()")
    require(re.fullmatch("[0-9A-F]+/[0-9A-F]+",fence))
    wait(lambda:replica.query(f"SELECT pg_last_wal_receive_lsn()>='{fence}'::pg_lsn")=="t")
    observations=[]
    for _ in range(5):
        gap=int(replica.query(f"SELECT pg_wal_lsn_diff('{fence}',pg_last_wal_replay_lsn())::bigint"))
        require(gap>0 and replica.query("SELECT max(id) FROM marks")=="1")
        observations.append(gap)
        time.sleep(.2)
    pause_us=micros(paused)
    start=tick()
    replica.query("SELECT pg_wal_replay_resume()")
    wait(lambda:replica.query(f"SELECT pg_last_wal_replay_lsn()>='{fence}'::pg_lsn")=="t")
    caught=micros(start)
    require(replica.state()==final)
    # Force the segment containing the target and both transactions into the archive.
    segment=primary.query("SELECT pg_walfile_name(pg_current_wal_lsn())")
    require(re.fullmatch("[0-9A-F]{24}",segment))
    primary.query("SELECT pg_switch_wal()")
    wait(lambda:primary.query(f"SELECT last_archived_wal>='{segment}' AND failed_count=0 FROM pg_stat_archiver")=="t")
    return (cut,instant,final,dict(gap_bytes=observations,pause_us=pause_us,catchup_us=caught,
           read_only_sqlstate="25006",stale_marker=1,remaining_to_fence_bytes=0,received=True,matched=True))


def failover(primary,replica,final):
    before=primary.timeline()
    t=tick()
    primary.stop("immediate")
    # No orchestrator is allowed to restart this old primary during or after promotion.
    require(primary.proc is None)
    fenced=micros(t)
    start=tick()
    replica.ctl("-w","-t","30","promote")
    wait(lambda:replica.query("SELECT pg_is_in_recovery()")=="f")
    ready=micros(start)
    promoted=replica.state()
    require(promoted==final)
    replica.query("BEGIN; INSERT INTO marks VALUES(4); UPDATE ledger SET n=n+1 WHERE id=1; COMMIT")
    write=micros(t)
    newer=replica.timeline()
    require(newer>before)
    changed=replica.state()
    require(changed["markers"]==[1,2,3,4] and changed["total"]==25001)
    replica.stop()
    replica.start()
    require(replica.query("SELECT pg_is_in_recovery()")=="f" and replica.state()==changed)
    replica.stop()
    return dict(fenced=True,fence_us=fenced,promotion_us=ready,through_write_us=write,
                old_timeline=before,new_timeline=newer,before=final,promoted=promoted,
                restarted=changed,writable=True)


def restore_to(lab,mode,target,expected):
    start=tick()
    directory=lab.clone(mode)
    (directory/"recovery.signal").touch()
    restore=lab.node(mode,55435)
    kind="time" if mode=="at_time" else "name"
    archive="missing" if mode=="gap" else "archive"
    restore.start([f"restore_command=cp ../{archive}/%f %p",f"recovery_target_{kind}={target}",
                   "recovery_target_action=promote","recovery_target_timeline=current"],negative=mode=="gap")
    if mode=="gap":
        shutil.rmtree(directory)
        return True
    wait(lambda:restore.query("SELECT pg_is_in_recovery()")=="f")
    duration=micros(start)
    state=restore.state()
    require(state==expected and restore.timeline()>1)
    restore.query("INSERT INTO marks VALUES(5)")
    require(restore.query("SELECT max(id) FROM marks")=="5")
    restore.stop()
    shutil.rmtree(directory)
    return dict(state=state,ready_us=duration,writable=True)


def drill(root,sock,stack,major):
    lab=Lab(root,sock,stack,major)
    (root/"archive").mkdir()
    (root/"missing").mkdir()
    lab.call(["initdb","--no-locale","-E","UTF8","--data-checksums","--auth=scram-sha-256",
              "--pwfile=initpw","-U","lab","-D","primary"])
    (root/"initpw").unlink()
    primary=lab.node("primary",55432)
    primary.start(["archive_mode=on","archive_command=test ! -f ../archive/%f && cp %p ../archive/%f"])
    version=primary.query("SHOW server_version").split()[0]
    require(version.startswith(f"{major}."))
    primary.query("CREATE TABLE ledger(id integer PRIMARY KEY,n integer NOT NULL,pad text NOT NULL);"
                  "INSERT INTO ledger SELECT i,0,repeat('r',64) FROM generate_series(1,50000) i;"
                  "CREATE TABLE marks(id integer PRIMARY KEY); INSERT INTO marks VALUES(1)")
    backups=backup(lab,primary)
    replica=standby(lab,primary)
    cut,instant,final,metrics=lag(primary,replica)
    promotion=failover(primary,replica,final)
    name="pcp_before_change"
    by_name=restore_to(lab,"by_name",name,cut)
    by_time=restore_to(lab,"at_time",instant+"+00",cut)
    rejected=restore_to(lab,"gap",name,cut)
    return dict(schema="pgchangeproof.recovery/1",engine=VERSION,postgres=version,backup=backups,
                lag=metrics,failover=promotion,pitr=dict(expected=cut,named=by_name,timestamp=by_time,
                missing_archive_rejected=rejected),cleanup=True)


def run(scratch,major):
    require(sys.platform.startswith("linux"))
    with tempfile.TemporaryDirectory(dir=scratch) as td, tempfile.TemporaryDirectory(dir="/tmp") as sockets:
        with ExitStack() as stack:
            report=drill(Path(td).resolve(),Path(sockets),stack,major)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg",required=True,type=int,choices=(16,17,18))
    parser.add_argument("--scratch",type=Path,required=True)
    args=parser.parse_args()
    os.umask(0o077)
    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupt)
    try:
        print(json.dumps(run(args.scratch,args.pg),sort_keys=True))
    except KeyboardInterrupt:
        parser.exit(130,"Interrupted recovery drill.\n")
    except (ValueError,OSError,subprocess.SubprocessError,IndexError):
        parser.exit(4,"Recovery drill failed. Discard this recording.\n")
