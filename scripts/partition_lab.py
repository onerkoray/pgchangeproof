"""Run two independent Linux guests on a private Ethernet segment with no uplink."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import socket
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stress_review import CLI
from release_info import VERSION

A, B = "192.0.2.11", "192.0.2.12"


def check(condition, message="invariant failed"):
    if not condition:
        raise ValueError(message)


def elapsed(start):
    return (time.monotonic_ns()-start)//1000


class Guest:
    def __init__(self, config, role, link):
        self.role = role
        self.pending = b""
        self.proc = subprocess.Popen(self.command(config, role, link), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     pass_fds=self.descriptors(link))
        self.debug = config.debug

    def descriptors(self, link):
        return (link.fileno(),)

    def command(self, config, role, link):
        return [str(config.qemu), "-L", str(config.firmware), "-bios", str(config.bios),
                "-accel", "tcg,thread=multi", "-cpu", "max", "-nodefaults", "-m", "900",
                "-smp", "2", "-display", "none", "-serial", "stdio", "-no-reboot",
                "-kernel", str(config.kernel), "-initrd", str(config.image),
                "-netdev", f"socket,id=lan,fd={link.fileno()}",
                "-device", f"virtio-net-pci,netdev=lan,romfile=,mac=52:54:00:00:00:{role}",
                "-append", "console=ttyS0 quiet panic=-1 random.trust_cpu=on no_timer_check"]

    def until(self, pattern, seconds):
        deadline = time.monotonic() + seconds
        while True:
            match = re.search(pattern, self.pending)
            if match:
                data, self.pending = self.pending[:match.start()], self.pending[match.end():]
                return data.decode().strip(), match[0].strip()
            timeout = deadline-time.monotonic()
            check(timeout > 0 and select.select([self.proc.stdout], [], [], timeout)[0], "guest timeout")
            chunk = os.read(self.proc.stdout.fileno(), 16384)
            if self.debug:
                print(self.role, chunk.decode(errors="replace"), file=sys.stderr, flush=True)
            check(chunk and len(self.pending)<1024**2, "guest console failed")
            self.pending += chunk.replace(b"\r", b"")

    def ready(self):
        self.until(f"READY {self.role}\n".encode(), 120)

    def run(self, cmd, seconds=120):
        check("\n" not in cmd and len(cmd)<3500)
        self.proc.stdin.write((cmd+"\n").encode())
        self.proc.stdin.flush()
        data, status = self.until(b"DONE_[01]\n", seconds)
        check(status==b"DONE_0", "guest operation failed")
        return data

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=15)


def boot(stack, config):
    left, right = socket.socketpair()
    with left, right:
        a = Guest(config, 11, left)
        stack.callback(a.stop)
        b = Guest(config, 12, right)
        stack.callback(b.stop)
    a.ready()
    b.ready()
    return a,b


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("qemu","firmware","bios","kernel","image"):
        p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--pg", required=True, type=int, choices=[16,17,18])
    p.add_argument("--debug",action="store_true",help="Show guest output on a private console")
    p.add_argument("--verifier",type=Path,default=CLI)
    return p.parse_args()


def as_pg(node, cmd, timeout=180):
    from shlex import quote
    return node.run("su postgres -c "+quote("export PGHOST=/tmp; "+cmd), timeout)


def sql(node, statement):
    from shlex import quote
    return as_pg(node, "psql -XAtqw -P pager=off -v ON_ERROR_STOP=1 -c "+quote(statement))


def wait(test, seconds=80):
    end=time.monotonic()+seconds
    while not test():
        check(time.monotonic()<end, "condition timed out")
        time.sleep(0.15)


def stage(name):
    print(name, file=sys.stderr, flush=True)


def setup(a, b, pg):
    pw=secrets.token_hex(20)
    for node in (a,b):
        as_pg(node, f"umask 077; echo '*:*:*:postgres:{pw}' > /tmp/.pgpass")
    stage("Initialize primary")
    as_pg(a, f"umask 077; echo {pw} >/tmp/pw; initdb -U postgres -D /db/data --no-locale -E UTF8 "
             "--auth-local=trust --auth-host=scram-sha-256 --pwfile=/tmp/pw --data-checksums >/tmp/init 2>&1",300)
    as_pg(a, f"echo 'host replication postgres {B}/32 scram-sha-256' >>/db/data/pg_hba.conf; "
             f"echo 'host postgres postgres {B}/32 scram-sha-256' >>/db/data/pg_hba.conf; "
             "echo \"listen_addresses='*'\" >>/db/data/postgresql.conf; "
             "echo \"unix_socket_directories='/tmp'\" >>/db/data/postgresql.conf; "
             "echo 'wal_sender_timeout=10000' >>/db/data/postgresql.conf; "
             "echo 'wal_receiver_timeout=10000' >>/db/data/postgresql.conf; "
             "echo 'wal_retrieve_retry_interval=250' >>/db/data/postgresql.conf; "
             "echo 'shared_buffers=24MB' >>/db/data/postgresql.conf; "
             "pg_ctl -D /db/data -l /tmp/db.log -w -t 90 start")
    version=sql(a,"SHOW server_version").split()[0]
    check(version.startswith(str(pg)+"."))
    sql(a,"CREATE TABLE ops(client int,seq int,val int,PRIMARY KEY(client,seq))")
    stage("Stream base backup across private NIC")
    as_pg(b, f"PGPASSFILE=/tmp/.pgpass pg_basebackup -D /db/data -h {A} -w -X stream --checkpoint=fast --no-slot",300)
    as_pg(b, f"echo \"primary_conninfo='host={A} user=postgres application_name=peer passfile=/tmp/.pgpass sslmode=disable'\""
             " >>/db/data/postgresql.conf; touch /db/data/standby.signal; pg_ctl -D /db/data -l /tmp/db.log -w -t 120 start")
    if b.debug:
        b.run("tail -n 12 /tmp/db.log; ls -l /db/data/standby.signal; tail -n 3 /db/data/postgresql.conf")
    wait(lambda:sql(a,"SELECT count(*) FROM pg_stat_replication WHERE state='streaming'")=="1")
    check(sql(b,"SHOW server_version").split()[0]==version)
    return version


def identity(node):
    return int(sql(node,"SELECT system_identifier FROM pg_control_system()"))


def check_candidate(config,b,source,position,fenced,expected):
    line=sql(b,"SELECT pg_is_in_recovery(),pg_get_wal_replay_pause_state(),pg_last_wal_replay_lsn(),"
               "timeline_id FROM pg_control_checkpoint()").split("|")
    data=dict(schema="pgchangeproof.ha-snapshot/1",source_system_id=source,candidate_system_id=identity(b),
              source_timeline=1,replay_timeline=int(line[3]),required_lsn=position,replay_lsn=line[2],
              source_fenced=fenced,in_recovery=line[0]=="t",replay_active=line[1]=="not paused")
    p=subprocess.run([config.verifier,"ha-check","--stdin"],input=json.dumps(data).encode(),capture_output=True,timeout=10)
    out=json.loads(p.stdout)
    check(p.returncode==int(bool(expected)) and out["reasons"]==expected and out["eligible"] is (not expected))
    return out["remaining_bytes"]


def partition(a,b,config,source):
    stage("Partition replication and verify both directions")
    for node,peer in [(a,B),(b,A)]:
        node.run(f"ping -c 1 -w 5 {peer} >/dev/null")
    b.run("ip link set eth0 down")
    start=time.monotonic_ns()
    for node,peer in [(a,B),(b,A)]:
        node.run(f"! ping -c 1 -w 2 {peer} >/dev/null 2>&1")
    wait(lambda:sql(a,"SELECT count(*) FROM pg_stat_replication")=="0")
    sql(a,"INSERT INTO ops SELECT 0,i,i*7 FROM generate_series(1,1000)i")
    pos=sql(a,"SELECT pg_current_wal_flush_lsn()")
    check(sql(b,"SELECT count(*) FROM ops")=="0")
    gap=check_candidate(config,b,source,pos,False,["source_not_fenced","behind_fence"])
    check(gap>0)
    down=elapsed(start)
    stage("Restore NIC and reconcile replay")
    start=time.monotonic_ns()
    b.run("ip link set eth0 up")
    wait(lambda:sql(b,"SELECT count(*) FROM ops")=="1000")
    catchup=elapsed(start)
    check(check_candidate(config,b,source,pos,False,["source_not_fenced"])==0)
    return dict(offline_us=down,catchup_us=catchup,gap_bytes=gap,inserted=1000,
                stale_blocked=True,unfenced_blocked=True,bidirectional_loss=True)


def launch_writer(b, client):
    from shlex import quote
    # An ID advances only after psql confirms the transaction. An ambiguous outcome
    # is retried with the same unique key, even if the endpoint changes.
    worker = f"""export PGUSER=postgres PGDATABASE=postgres PGAPPNAME=writer{client} PGSSLMODE=disable
export PGPASSFILE=/tmp/.pgpass PGCONNECT_TIMEOUT=2
i=1; ok=0; errors=0
while [ "$ok" -lt 3 ]; do
  host={A}; delay=1
  if [ -f /tmp/switch ]; then host=/tmp; delay=0; fi
  if timeout 15 psql -XAtqw -P pager=off -h "$host" -v ON_ERROR_STOP=1 -c "BEGIN; INSERT INTO ops VALUES({client},$i,$i*7) ON CONFLICT DO NOTHING; SELECT pg_sleep($delay); COMMIT" >/dev/null 2>&1; then
    if [ "$host" = /tmp ]; then ok=$((ok+1)); echo "$i" >>/tmp/new{client}; else echo "$i" >>/tmp/old{client}; fi
    i=$((i+1))
  else
    errors=$((errors+1)); sleep 0.1
  fi
done
echo "$errors" >/tmp/done{client}"""
    import base64
    code=base64.b64encode(worker.encode()).decode()
    path=f"/tmp/client{client}"
    b.run(f"echo {code} | base64 -d >{path}; su postgres -c {quote('sh '+path)} </dev/null >/tmp/log{client} 2>&1 &")


def loaded(a,b,config,source):
    stage("Require synchronous apply and start two writing clients")
    sql(a,"ALTER SYSTEM SET synchronous_standby_names = 'FIRST 1 (peer)'")
    sql(a,"ALTER SYSTEM SET synchronous_commit = 'remote_apply'")
    sql(a,"SELECT pg_reload_conf()")
    wait(lambda:sql(a,"SELECT count(*) FROM pg_stat_replication WHERE sync_state='sync'")=="1")
    check(sql(a,"SHOW synchronous_commit")=="remote_apply")
    for client in (1,2):
        launch_writer(b,client)
    wait(lambda:b.run("if [ -s /tmp/old1 ] && [ -s /tmp/old2 ]; then echo yes; fi")=="yes",120)
    fence=sql(a,"SELECT pg_current_wal_flush_lsn()")
    wait(lambda:sql(b,f"SELECT pg_last_wal_replay_lsn()>='{fence}'::pg_lsn")=="t")
    wait(lambda:int(sql(a,"SELECT count(*) FROM pg_stat_activity WHERE application_name IN "
                          "('writer1','writer2') AND wait_event='PgSleep'"))>=1)
    stage("Hard stop the writer VM during a live transaction")
    start=time.monotonic_ns()
    a.stop()
    check(a.proc.returncode==-9)
    stopped=elapsed(start)
    check(check_candidate(config,b,source,fence,True,[])==0)
    t=time.monotonic_ns()
    check(sql(b,"SELECT pg_promote(false)")=="t")
    wait(lambda:sql(b,"SELECT pg_is_in_recovery()")=="f")
    promotion=elapsed(t)
    b.run("touch /tmp/switch")
    wait(lambda:b.run("if [ -s /tmp/new1 ] || [ -s /tmp/new2 ]; then echo yes; fi")=="yes")
    first=elapsed(start)
    wait(lambda:b.run("if [ -s /tmp/done1 ] && [ -s /tmp/done2 ]; then echo yes; fi")=="yes")
    both=elapsed(start)
    stage("Reconcile client acknowledgements and restart the promoted writer")
    clients=[]
    for i in (1,2):
        old=list(map(int,b.run(f"cat /tmp/old{i}").split()))
        new=list(map(int,b.run(f"cat /tmp/new{i}").split()))
        check(len(old)>0 and len(new)==3 and old+new==list(range(1,len(old)+4)))
        clients.append(dict(id=i,before=len(old),after=3,retries=int(b.run(f"cat /tmp/done{i}"))))
    def reconcile():
        expected=[1000]+[x["before"]+x["after"] for x in clients]
        rows=sql(b,"SELECT client,count(*),min(seq),max(seq),count(*) FILTER (WHERE val<>seq*7) "
                   "FROM ops GROUP BY client ORDER BY client")
        check(rows=="\n".join(f"{i}|{n}|1|{n}|0" for i,n in enumerate(expected)),"ledger mismatch")
        return sum(expected)
    count=reconcile()
    check(sql(b,"INSERT INTO ops VALUES (1,1,7) ON CONFLICT DO NOTHING RETURNING seq")=="")
    as_pg(b,"pg_ctl -D /db/data -w -t 100 -l /tmp/db.log restart")
    check(sql(b,"SELECT pg_is_in_recovery(),timeline_id FROM pg_control_checkpoint()")=="f|2")
    check(reconcile()==count)
    as_pg(b,"pg_ctl -D /db/data -w -t 100 stop")
    return dict(clients=clients,rows=count,missing_acks=0,duplicate_rows=0,vm_exit_confirmed=True,
                first_ack_us=first,all_writers_done_us=both,stop_us=stopped,promote_us=promotion,
                writer_in_transaction=True,remote_apply=True,restart_verified=True,timelines=[1,2])


def finish(a,b,config,version,source,loss):
    result=loaded(a,b,config,source)
    b.stop()
    return dict(schema="pgchangeproof.partition/1",engine=VERSION,postgres=version,admission=False,
                topology="two-qemu-guests",storage="initramfs",partition=loss,cutover=result,
                image_sha256=hashlib.sha256(config.image.read_bytes()).hexdigest(),cleanup=True)


def run(config):
    check(subprocess.check_output([config.verifier,"--version"],timeout=10).strip()==("pcp-cli "+VERSION).encode())
    with ExitStack() as stack:
        a,b=boot(stack,config)
        try:
            version=setup(a,b,config.pg)
            source=identity(a)
            loss=partition(a,b,config,source)
            return finish(a,b,config,version,source,loss)
        except Exception:
            if config.debug:
                for node in (a,b):
                    if node.proc.poll() is None:
                        node.run("tail -n 8 /tmp/init /tmp/db.log /tmp/log* 2>/dev/null || true")
            raise


if __name__=="__main__":
    config=arguments()
    try:
        print(json.dumps(run(config),sort_keys=True,indent=2))
    except (ValueError,IndexError,OSError,subprocess.SubprocessError) as e:
        if config.debug:
            raise
        sys.exit("Incomplete VM drill. Discard this attempt.")
