"""Inject compound network, storage and power faults into three PostgreSQL guests and one client guest."""
import argparse
from contextlib import ExitStack
import hashlib
import heapq
import json
import os
from pathlib import Path
import random
import selectors
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import partition_lab as lab
from partition_lab import Guest, as_pg, check, elapsed, identity, sql, stage, wait
from release_info import VERSION
from stress_review import CLI

NORTH, EAST, WEST, CLIENT = 11, 12, 13, 14
NAMES = {NORTH:"north", EAST:"east", WEST:"west"}
WRITERS = (1,2)
ISOLATED_KEY = 9
SECONDS_WITHOUT_ACK = 5
CLIENT_TIMEOUT = 8
RATE = 12
DISK_BYTES = 512*1024**2


def address(role):
    return f"192.0.2.{role}"


class Fabric(threading.Thread):
    """Forward Ethernet frames between guests and apply independent faults to each direction."""
    def __init__(self, seed):
        super().__init__(daemon=True)
        self.random = random.Random(seed)
        self.lock = threading.Lock()
        self.ports, self.inbox, self.outbox = {}, {}, {}
        self.rules, self.dropped = {}, {}
        self.delayed = []
        self.serial = 0
        self.closing = False
        self.selector = selectors.DefaultSelector()
        self.wake, self.waker = socket.socketpair()
        self.selector.register(self.wake, selectors.EVENT_READ, None)

    def attach(self, role):
        ours, theirs = socket.socketpair()
        ours.setblocking(False)
        with self.lock:
            self.ports[role], self.inbox[role], self.outbox[role] = ours, bytearray(), bytearray()
            self.selector.register(ours, selectors.EVENT_READ, role)
        self.waker.send(b"x")
        return theirs

    def detach(self, role):
        with self.lock:
            port = self.ports.pop(role, None)
            if port is not None:
                self.selector.unregister(port)
                port.close()

    def rule(self, source, target, loss=0.0, delay=0.0):
        with self.lock:
            self.rules[source, target] = (loss, delay)

    def block(self, source, *targets):
        for target in targets:
            self.rule(source, target, loss=1.0)

    def isolate(self, role, *peers):
        for peer in peers:
            self.block(role, peer)
            self.block(peer, role)

    def heal(self, role=None, *peers):
        with self.lock:
            for pair in list(self.rules):
                if role is None or (role in pair and (not peers or set(pair)-{role} <= set(peers))):
                    del self.rules[pair]

    def drops(self, source, target):
        with self.lock:
            return self.dropped.get((source,target),0)

    def route(self, source, frame):
        prefix, last = frame[4:9], frame[9]
        exact = prefix == b"\x52\x54\0\0\0"
        for target in self.ports:
            if target == source or (exact and int(f"{last:02x}") != target):
                continue
            loss, delay = self.rules.get((source,target),(0.0,0.0))
            if loss and self.random.random() < loss:
                self.dropped[source,target] = self.dropped.get((source,target),0)+1
            elif delay:
                self.serial += 1
                due = time.monotonic()+delay*(0.5+self.random.random())
                heapq.heappush(self.delayed,(due,self.serial,target,bytes(frame)))
            else:
                self.enqueue(target,frame)

    def enqueue(self, target, frame):
        queue = self.outbox[target]
        if target in self.ports and len(queue) < 8*1024**2:
            queue += frame

    def receive(self, role, port):
        try:
            data = port.recv(262144)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            self.selector.unregister(port)
            port.close()
            self.ports.pop(role)
            return
        buffer = self.inbox[role]
        buffer += data
        while len(buffer) >= 4:
            size = 4+struct.unpack(">I",buffer[:4])[0]
            if len(buffer) < size:
                break
            if size >= 18:
                self.route(role,buffer[:size])
            del buffer[:size]

    def run(self):
        while not self.closing:
            with self.lock:
                pause = 0.5
                if self.delayed:
                    pause = max(0.0,min(pause,self.delayed[0][0]-time.monotonic()))
            events = self.selector.select(pause)
            with self.lock:
                for key,mask in events:
                    if key.data is None:
                        self.wake.recv(64)
                    elif self.ports.get(key.data) is key.fileobj and mask & selectors.EVENT_READ:
                        self.receive(key.data,key.fileobj)
                now = time.monotonic()
                while self.delayed and self.delayed[0][0] <= now:
                    _,_,target,frame = heapq.heappop(self.delayed)
                    self.enqueue(target,frame)
                for role,port in list(self.ports.items()):
                    queue = self.outbox[role]
                    if queue:
                        try:
                            del queue[:port.send(memoryview(bytes(queue[:262144])))]
                        except BlockingIOError:
                            pass
                        except OSError:
                            queue.clear()
                    interest = selectors.EVENT_READ | (selectors.EVENT_WRITE if queue else 0)
                    self.selector.modify(port,interest,role)

    def close(self):
        self.closing = True
        self.waker.send(b"x")
        self.join(timeout=10)
        for port in self.ports.values():
            port.close()
        self.wake.close()
        self.waker.close()
        self.selector.close()


class Node(Guest):
    """A guest with a private disk that survives power loss and a throttle for that disk."""
    def __init__(self, config, role, fabric, disk):
        self.disk = disk
        self.monitor, self.remote = socket.socketpair()
        self.monitor.settimeout(30)
        with fabric.attach(role) as link, self.remote:
            super().__init__(config,role,link)
        self.replies = self.monitor.makefile("rb")
        json.loads(self.replies.readline())
        self.control("qmp_capabilities")

    def descriptors(self, link):
        return link.fileno(), self.remote.fileno()

    def command(self, config, role, link):
        base = super().command(config,role,link)
        base[base.index("-m")+1] = "640" if self.disk else "400"
        base[base.index("-smp")+1] = "1"
        base += ["-chardev",f"socket,id=control,fd={self.remote.fileno()}","-mon","chardev=control,mode=control"]
        if self.disk:
            base += ["-drive",f"if=none,id=data,format=raw,file={self.disk}",
                     "-device","virtio-blk-pci,drive=data,id=disk"]
        return base

    def ready(self):
        self.until(f"READY {self.role}\n".encode(),300)

    def control(self, name, **arguments):
        self.monitor.sendall(json.dumps(dict(execute=name,arguments=arguments)).encode()+b"\n")
        while True:
            reply = json.loads(self.replies.readline())
            check("error" not in reply,f"monitor command failed: {reply.get('error')}")
            if "return" in reply:
                return

    def throttle(self, operations):
        limits = dict.fromkeys(("bps","bps_rd","bps_wr","iops_rd","iops_wr"),0)
        self.control("block_set_io_throttle",device="data",iops=operations,**limits)

    def stop(self):
        super().stop()
        self.replies.close()
        self.monitor.close()


class Cluster:
    def __init__(self, config, stack, folder):
        self.config, self.stack, self.folder = config, stack, folder
        self.fabric = Fabric(config.seed)
        self.fabric.start()
        stack.callback(self.fabric.close)
        self.nodes = {}

    def boot(self, *roles):
        for role in roles:
            disk = None
            if role != CLIENT:
                disk = self.folder/f"{NAMES[role]}.raw"
                if not disk.exists():
                    with disk.open("xb") as f:
                        f.truncate(DISK_BYTES)
                    subprocess.run(["mke2fs","-q","-t","ext4","-m","0",disk],check=True,timeout=60)
            self.nodes[role] = Node(self.config,role,self.fabric,disk)
            self.stack.callback(self.nodes[role].stop)
        for role in roles:
            self.nodes[role].ready()

    def kill(self, role):
        node = self.nodes.pop(role)
        node.stop()
        self.fabric.detach(role)
        check(node.proc.returncode == -9)

    def __getitem__(self, role):
        return self.nodes[role]


def setting(node, *lines):
    # Without a flush, an abrupt power loss can leave zero bytes at the end of the edited file.
    as_pg(node,"; ".join(f'echo "{line}" >>/db/data/postgresql.conf' for line in lines)+"; sync")


def start(node):
    as_pg(node,"pg_ctl -D /db/data -l /tmp/db.log -w -t 170 start",200)


def halt(node, mode="fast"):
    as_pg(node,f"pg_ctl -D /db/data -m {mode} -w -t 170 stop",200)


def upstream(role, leader):
    return (f"primary_conninfo='host={address(leader)} user=postgres application_name={NAMES[role]} "
            "passfile=/tmp/.pgpass sslmode=disable connect_timeout=5'")


def follow(cluster, role, leader):
    setting(cluster[role],upstream(role,leader))
    sql(cluster[role],"SELECT pg_reload_conf()")


def streaming(node):
    return sql(node,"SELECT coalesce(string_agg(application_name,',' ORDER BY application_name),'') "
                    "FROM pg_stat_replication WHERE state='streaming' AND sync_state='quorum'")


def password(node, secret):
    as_pg(node,f"umask 077; echo '*:*:*:postgres:{secret}' > /tmp/.pgpass")


def provision(cluster, pg, secret):
    north = cluster[NORTH]
    for node in cluster.nodes.values():
        password(node,secret)
    stage("Initialize the first primary")
    as_pg(north,f"umask 077; echo {secret} >/tmp/pw; initdb -U postgres -D /db/data --no-locale -E UTF8 "
                "--auth-local=trust --auth-host=scram-sha-256 --pwfile=/tmp/pw --data-checksums "
                ">/tmp/init 2>&1 && rm /tmp/pw",400)
    as_pg(north,"echo 'host replication,postgres postgres 192.0.2.0/24 scram-sha-256' >>/db/data/pg_hba.conf; "
                "echo 'host replication postgres 192.0.2.0/24 scram-sha-256' >>/db/data/pg_hba.conf")
    setting(north,"listen_addresses='*'","unix_socket_directories='/tmp'","wal_sender_timeout=5000",
            "wal_receiver_timeout=5000","wal_retrieve_retry_interval=250","shared_buffers=24MB",
            "wal_keep_size=128MB","max_wal_size=96MB","wal_log_hints=on","max_connections=40",
            "synchronous_commit=remote_apply")
    start(north)
    version = sql(north,"SHOW server_version").split()[0]
    check(version.startswith(f"{pg}."))
    sql(north,"CREATE TABLE ops(client int,seq int,val int,tries int NOT NULL DEFAULT 1,PRIMARY KEY(client,seq))")
    stage("Clone two standbys over the private network")
    for role in (EAST,WEST):
        as_pg(cluster[role],"PGPASSFILE=/tmp/.pgpass pg_basebackup -D /db/data "
              f"-h {address(NORTH)} -w -X stream --checkpoint=fast --no-slot; touch /db/data/standby.signal",400)
        setting(cluster[role],upstream(role,NORTH),QUORUM)
        start(cluster[role])
    setting(north,QUORUM)
    sql(north,"SELECT pg_reload_conf()")
    wait(lambda:streaming(north) == "east,west",120)
    check(sql(north,"SHOW synchronous_commit") == "remote_apply")
    return version


QUORUM = "synchronous_standby_names='ANY 1 (north,east,west)'"


class Clients:
    """Two writers that reuse a key until a commit is acknowledged and always write on retry."""
    def __init__(self, guest):
        self.guest = guest
        import base64
        hosts = ",".join(address(r) for r in NAMES)
        for client in WRITERS:
            worker = f"""export PGPASSFILE=/tmp/.pgpass PGAPPNAME=writer{client}
target='host={hosts} user=postgres dbname=postgres sslmode=disable connect_timeout=2 target_session_attrs=read-write'
i=1; errors=0
while [ ! -f /tmp/finish ]; do
  if timeout {CLIENT_TIMEOUT} psql "$target" -XAtqw -v ON_ERROR_STOP=1 -c "INSERT INTO ops VALUES({client},$i,$i*7) ON CONFLICT (client,seq) DO UPDATE SET tries=ops.tries+1" >/tmp/out{client} 2>&1 && ! [ -s /tmp/out{client} ]; then
    read -r up idle </proc/uptime; echo "$i $up" >>/tmp/ack{client}; i=$((i+1)); sleep 0.3
  else
    errors=$((errors+1)); echo "$errors" >/tmp/errors{client}; sleep 0.2
  fi
done
touch /tmp/finished{client}
"""
            code = base64.b64encode(worker.encode()).decode()
            guest.run(f"echo {code} | base64 -d >/tmp/client{client}; touch /tmp/ack{client}; "
                      f"chown postgres /tmp/ack{client}; su postgres -c 'sh /tmp/client{client}' "
                      "</dev/null >/dev/null 2>&1 &")

    def clock(self):
        whole,part = self.guest.run("cut -d' ' -f1 /proc/uptime").split(".")
        return int(whole)*1000+int(part)*10

    def counts(self):
        return [int(self.guest.run(f"wc -l </tmp/ack{c}")) for c in WRITERS]

    def progress(self, steps=2, seconds=180):
        """Acknowledgements that arrive after this call prove that the current topology accepts writes."""
        before = self.counts()
        wait(lambda:all(n >= m+steps for n,m in zip(self.counts(),before)),seconds)

    def silent(self, seconds=SECONDS_WITHOUT_ACK):
        """An outcome in flight may still arrive. Require a complete quiet interval after it."""
        end = time.monotonic()+90+seconds
        while True:
            before,opened = self.counts(),self.clock()
            time.sleep(seconds)
            if self.counts() == before:
                return dict(from_ms=opened,to_ms=self.clock())
            check(time.monotonic() < end,"commit acknowledged without a standby")

    def finish(self):
        self.guest.run("touch /tmp/finish")
        wait(lambda:self.guest.run("ls /tmp/finished* 2>/dev/null | wc -l") == str(len(WRITERS)),90)
        result = []
        for client in WRITERS:
            rows = [line.split() for line in self.guest.run(f"cat /tmp/ack{client}").splitlines()]
            check([int(n) for n,_ in rows] == list(range(1,len(rows)+1)))
            times = [int(t.replace(".",""))*10 for _,t in rows]
            result.append(dict(id=client,ack_ms=times,
                               errors=int(self.guest.run(f"cat /tmp/errors{client} 2>/dev/null || echo 0"))))
        return result


class Recorder:
    """Name every fault and keep the client clock at its boundaries."""
    def __init__(self, clients):
        self.clients, self.events = clients, []

    def __call__(self, name, action):
        stage(name)
        opened, began = self.clients.clock(), time.monotonic_ns()
        facts = action() or {}
        self.events.append(dict(facts,name=name,from_ms=opened,to_ms=self.clients.clock(),
                                controller_us=elapsed(began)))


def observe(cluster, role, source, fence, fenced, expected):
    # The control file reports a new timeline only after a restart point.
    sql(cluster[role],"CHECKPOINT")
    line = sql(cluster[role],"SELECT pg_is_in_recovery(),pg_get_wal_replay_pause_state(),"
               "pg_last_wal_replay_lsn(),timeline_id FROM pg_control_checkpoint()").split("|")
    data = dict(schema="pgchangeproof.ha-snapshot/1",source_system_id=source["system"],
                candidate_system_id=identity(cluster[role]),source_timeline=source["timeline"],
                replay_timeline=int(line[3]),required_lsn=fence,replay_lsn=line[2],source_fenced=fenced,
                in_recovery=line[0] == "t",replay_active=line[1] == "not paused")
    done = subprocess.run([cluster.config.verifier,"ha-check","--stdin"],input=json.dumps(data).encode(),
                          capture_output=True,timeout=30)
    out = json.loads(done.stdout)
    check(done.returncode == int(bool(expected)) and out["reasons"] == expected,"unexpected candidate decision")
    return out["remaining_bytes"]


def promote(cluster, role, *peers):
    check(sql(cluster[role],"SELECT pg_promote(false)") == "t")
    wait(lambda:sql(cluster[role],"SELECT pg_is_in_recovery()") == "f",150)
    for peer in peers:
        follow(cluster,peer,role)


def members(cluster, leader, *roles):
    expected = ",".join(sorted(NAMES[r] for r in roles))
    wait(lambda:streaming(cluster[leader]) == expected,150)


def pending(node, application=None):
    clause = f" AND application_name='{application}'" if application else ""
    return int(sql(node,"SELECT count(*) FROM pg_stat_activity WHERE wait_event='SyncRep'"+clause))


def trial(cluster, clients, source):
    """Return the ordered fault observations. Any violated safety rule raises immediately."""
    net = cluster.fabric
    record = Recorder(clients)

    def baseline():
        clients.progress(3)

    def one_way(source_role, target):
        before = net.drops(source_role,target)
        net.block(source_role,target)
        members(cluster,NORTH,WEST)
        clients.progress()
        dropped = net.drops(source_role,target)-before
        check(dropped > 0)
        net.heal()
        members(cluster,NORTH,EAST,WEST)
        return dict(dropped_frames=dropped)

    def degraded():
        before = [net.drops(NORTH,r) for r in (EAST,WEST)]
        for peer in (EAST,WEST):
            net.rule(NORTH,peer,loss=0.1,delay=0.05)
            net.rule(peer,NORTH,loss=0.1,delay=0.05)
        clients.progress(4)
        dropped = sum(net.drops(NORTH,r)-n for r,n in zip((EAST,WEST),before))
        net.heal()
        members(cluster,NORTH,EAST,WEST)
        return dict(dropped_frames=dropped)

    def slow_storage():
        for role in (EAST,WEST):
            cluster[role].throttle(RATE)
        clients.progress()
        for role in (EAST,WEST):
            cluster[role].throttle(0)
        return dict(operations_per_second=RATE)

    def no_quorum():
        net.isolate(NORTH,EAST,WEST)
        wait(lambda:sql(cluster[NORTH],"SELECT count(*) FROM pg_stat_replication") == "0",60)
        wait(lambda:pending(cluster[NORTH]) > 0,60)
        # Outlast the client timeout so that both writers retry a commit with an unknown outcome.
        quiet = clients.silent(CLIENT_TIMEOUT+6)
        check(pending(cluster[NORTH]) > 0)
        net.heal()
        clients.progress()
        members(cluster,NORTH,EAST,WEST)
        return dict(quiet=quiet)

    def partitioned_loss():
        net.isolate(EAST,NORTH,WEST,CLIENT)
        members(cluster,NORTH,WEST)
        clients.progress(3)
        fence = sql(cluster[NORTH],"SELECT pg_current_wal_flush_lsn()")
        wait(lambda:sql(cluster[WEST],f"SELECT pg_last_wal_replay_lsn()>='{fence}'::pg_lsn") == "t")
        check(observe(cluster,WEST,source,fence,False,["source_not_fenced"]) == 0)
        net.isolate(NORTH,WEST,CLIENT)
        as_pg(cluster[NORTH],"PGAPPNAME=isolated psql -XAtqw -c "
              f"\"INSERT INTO ops VALUES({ISOLATED_KEY},1,7)\" </dev/null >/tmp/isolated 2>&1 &")
        wait(lambda:pending(cluster[NORTH],"isolated") == 1,60)
        check(cluster[WEST].proc.poll() is None)
        cluster.kill(NORTH)
        gap = observe(cluster,EAST,source,fence,True,["behind_fence"])
        check(gap > 0 and observe(cluster,WEST,source,fence,True,[]) == 0)
        promote(cluster,WEST)
        quiet = clients.silent()
        net.heal(EAST,WEST,CLIENT)
        follow(cluster,EAST,WEST)
        members(cluster,WEST,EAST)
        clients.progress()
        return dict(stale_gap_bytes=gap,rejected="east",promoted="west",timeline=2,isolated_writer_pending=True,
                    quiet=quiet)

    def standby_power_loss():
        cluster.kill(EAST)
        wait(lambda:sql(cluster[WEST],"SELECT count(*) FROM pg_stat_replication") == "0",60)
        quiet = clients.silent()
        cluster.boot(EAST)
        password(cluster[EAST],cluster.secret)
        start(cluster[EAST])
        members(cluster,WEST,EAST)
        clients.progress()
        return dict(quiet=quiet)

    def returned_primary():
        net.isolate(NORTH,EAST,WEST,CLIENT)
        cluster.boot(NORTH)
        north = cluster[NORTH]
        password(north,cluster.secret)
        start(north)
        check(sql(north,"SELECT pg_is_in_recovery()") == "f")
        divergent = int(sql(north,f"SELECT count(*) FROM ops WHERE client={ISOLATED_KEY}"))
        check(divergent == 1)
        probe = f"PGPASSFILE=/tmp/.pgpass psql 'host={address(NORTH)} connect_timeout=3 sslmode=disable' -XAtqwc 'SELECT 1'"
        cluster[CLIENT].run(f"! su postgres -c \"{probe}\" >/dev/null 2>&1")
        clients.progress()
        halt(north)
        net.heal(NORTH)
        as_pg(north,"PGPASSFILE=/tmp/.pgpass pg_rewind -D /db/data --source-server="
              f"'host={address(WEST)} user=postgres dbname=postgres sslmode=disable' >/tmp/rewind 2>&1; "
              "touch /db/data/standby.signal",400)
        setting(north,upstream(NORTH,WEST))
        start(north)
        members(cluster,WEST,NORTH,EAST)
        check(sql(north,f"SELECT count(*) FROM ops WHERE client={ISOLATED_KEY}") == "0")
        clients.progress()
        return dict(fence_verified_from_client=True,divergent_rows_removed=divergent,rewound="north")

    def switchback():
        sql(cluster[WEST],"CHECKPOINT")
        halt(cluster[WEST])
        fence = as_pg(cluster[WEST],"pg_controldata -D /db/data | sed -n 's/^Latest checkpoint location: *//p'")
        check(observe(cluster,NORTH,dict(source,timeline=2),fence,True,[]) == 0)
        promote(cluster,NORTH,EAST)
        as_pg(cluster[WEST],"touch /db/data/standby.signal")
        setting(cluster[WEST],upstream(WEST,NORTH))
        start(cluster[WEST])
        members(cluster,NORTH,EAST,WEST)
        clients.progress()
        return dict(promoted="north",timeline=3)

    def full_disk():
        north = cluster[NORTH]
        north.run("fallocate -l $(($(stat -f -c %a /db)*$(stat -f -c %S /db)-1048576)) /db/ballast; "
                  "cat /dev/zero >/db/rest 2>/dev/null || true; sync",200)
        free = int(north.run("stat -f -c %a /db"))
        check(free < 16)
        as_pg(north,"psql -XAtqw -v VERBOSITY=sqlstate -c \"CREATE TABLE bulk AS SELECT i,repeat('x',400) s "
                    "FROM generate_series(1,60000) i\" >/tmp/bulk 2>&1; cat /tmp/bulk >/dev/null",200)
        output = north.run("tail -n 1 /tmp/bulk")
        north.run("rm /db/ballast /db/rest; sync")
        alive = as_pg(north,"if pg_ctl -D /db/data status >/dev/null; then echo yes; else echo no; fi") == "yes"
        if alive:
            as_pg(north,"for i in $(seq 1 60); do psql -XAtqwc 'SELECT 1' >/dev/null 2>&1 && exit 0; sleep 1; done; exit 1",200)
        else:
            start(north)
        check(sql(north,"SELECT count(*) FROM pg_class WHERE relname='bulk'") == "0")
        check("53100" in output or "connection" in output or "server" in output or "57P0" in output)
        members(cluster,NORTH,EAST,WEST)
        clients.progress()
        return dict(free_blocks=free,statement_rejected=True,outcome="statement" if "53100" in output else "restart")

    def repeated_loss():
        clients.progress()
        sql(cluster[NORTH],"CHECKPOINT")
        fence = sql(cluster[NORTH],"SELECT pg_current_wal_flush_lsn()")
        wait(lambda:sql(cluster[NORTH],"SELECT count(*) FROM pg_stat_replication "
                                       f"WHERE replay_lsn>='{fence}'::pg_lsn") == "2",90)
        cluster.kill(NORTH)
        chosen = EAST
        for role in (EAST,WEST):
            wait(lambda r=role:sql(cluster[r],"SELECT count(*) FROM pg_stat_wal_receiver WHERE status='streaming'") == "0" and
                 sql(cluster[r],"SELECT pg_last_wal_replay_lsn()>=pg_last_wal_receive_lsn()") == "t",60)
        ahead = sql(cluster[EAST],"SELECT pg_last_wal_replay_lsn()")
        if sql(cluster[WEST],f"SELECT pg_last_wal_replay_lsn()>'{ahead}'::pg_lsn") == "t":
            chosen = WEST
        other = WEST if chosen == EAST else EAST
        check(observe(cluster,chosen,dict(source,timeline=3),fence,True,[]) == 0)
        promote(cluster,chosen,other)
        members(cluster,chosen,other)
        clients.progress()
        cluster.leader, cluster.peer = chosen, other
        return dict(promoted=NAMES[chosen],timeline=4)

    record("baseline",baseline)
    record("one_way_to_standby",lambda:one_way(NORTH,EAST))
    record("one_way_from_standby",lambda:one_way(EAST,NORTH))
    record("loss_and_delay",degraded)
    record("slow_standby_storage",slow_storage)
    record("primary_without_quorum",no_quorum)
    record("primary_loss_during_partition",partitioned_loss)
    record("last_standby_power_loss",standby_power_loss)
    record("former_primary_return",returned_primary)
    record("planned_switchback",switchback)
    record("full_primary_disk",full_disk)
    record("repeated_primary_loss",repeated_loss)
    return record.events


def ledger(node, acknowledgements):
    """Every acknowledged key exists once. One newer key per client may have an unknown outcome."""
    rows = sql(node,"SELECT client,count(*),min(seq),max(seq),count(*) FILTER (WHERE val<>seq*7),sum(tries-1) "
                    "FROM ops GROUP BY client ORDER BY client").splitlines()
    result = []
    check(len(rows) == len(acknowledgements),"unexpected client")
    for line,client in zip(rows,acknowledgements):
        name,count,low,high,wrong,retries = map(int,line.split("|"))
        done = len(client["ack_ms"])
        check(name == client["id"] and low == 1 and count == high and wrong == 0,"ledger mismatch")
        check(done <= count <= done+1,"acknowledged write is missing")
        result.append(dict(id=name,rows=count,acknowledged=done,unknown=count-done,retried=retries))
    return result


def complete(cluster, clients):
    stage("Stop clients and reconcile both surviving servers")
    acknowledgements = clients.finish()
    leader, peer = cluster[cluster.leader], cluster[cluster.peer]
    boundary = sql(leader,"SELECT pg_current_wal_flush_lsn()")
    wait(lambda:sql(peer,f"SELECT pg_last_wal_replay_lsn()>='{boundary}'::pg_lsn") == "t",120)
    rows = ledger(leader,acknowledgements)
    check(ledger(peer,acknowledgements) == rows)
    halt(leader)
    halt(peer)
    for node in (leader,peer):
        report = as_pg(node,"pg_checksums --check -D /db/data",300)
        check("Bad checksums:" in report and report.split("Bad checksums:")[1].split()[0] == "0")
    start(leader)
    check(ledger(leader,acknowledgements) == rows)
    halt(leader)
    return acknowledgements, rows


def run(config):
    check(subprocess.check_output([config.verifier,"--version"],timeout=10).strip() == ("pcp-cli "+VERSION).encode())
    check(os.geteuid() != 0 and config.scratch.is_dir() and not config.scratch.is_symlink())
    began = time.monotonic_ns()
    with tempfile.TemporaryDirectory(dir=config.scratch) as folder, ExitStack() as stack:
        import secrets
        cluster = Cluster(config,stack,Path(folder))
        cluster.secret = secrets.token_hex(20)
        try:
            cluster.boot(NORTH,EAST,WEST,CLIENT)
            kernel = cluster[NORTH].run("uname -r")
            version = provision(cluster,config.pg,cluster.secret)
            source = dict(system=identity(cluster[NORTH]),timeline=1)
            clients = Clients(cluster[CLIENT])
            events = trial(cluster,clients,source)
            acknowledgements, rows = complete(cluster,clients)
        except Exception:
            if config.debug:
                for role,node in cluster.nodes.items():
                    if node.proc.poll() is None:
                        node.run("tail -n 25 /tmp/init /tmp/db.log /tmp/bulk /tmp/rewind /tmp/out* /tmp/errors* 2>/dev/null || true")
            raise
    check(not Path(folder).exists())
    return dict(schema="pgchangeproof.failover/1",engine=VERSION,postgres=version,admission=False,
                topology="four-qemu-guests",storage="virtio-ext4",kernel=kernel,seed=config.seed,
                image_sha256=hashlib.sha256(config.image.read_bytes()).hexdigest(),
                quorum="ANY 1",commit="remote_apply",events=events,clients=acknowledgements,ledger=rows,
                restart_verified=True,checksums_verified=True,controller_us=elapsed(began),cleanup=True)


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("qemu","firmware","bios","kernel","image","scratch"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--pg",required=True,type=int,choices=[16,17,18])
    p.add_argument("--seed",type=int,required=True,help="Seed for frame loss and delay")
    p.add_argument("--debug",action="store_true",help="Show guest output on a private console")
    p.add_argument("--verifier",type=Path,default=CLI)
    return p.parse_args()


if __name__ == "__main__":
    os.umask(0o077)
    config = arguments()
    def cancel(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,cancel)
    try:
        print(json.dumps(run(config),sort_keys=True,indent=1))
    except KeyboardInterrupt:
        sys.exit("Cancelled. Discard this attempt.")
    except (ValueError,IndexError,KeyError,OSError,subprocess.SubprocessError) as error:
        if config.debug:
            raise
        sys.exit("Incomplete failover trial. Discard this attempt.")
