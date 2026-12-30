# Network partitions and failover under load

## What this experiment measures

Two separate Linux kernels run PostgreSQL on an isolated Ethernet segment. The host connects their virtual network cards with a private socket pair. Neither guest has a route to the Internet or a shared database directory. Both guest kernels, the test driver and the power control share one physical host. The memory-backed guest filesystems are disposable. The native endurance campaign uses separate filesystems and processes.

Each major runs once with two application writers. The test isolates replication before introducing client load. It intentionally heals the link before forcing writer loss. An indefinite partition, loss of the standby, simultaneous loss of both VMs and an independent host failure remain outside the measured scenarios.

## Sequence and safety rules

1. Initialize a checksummed cluster with a generated lab password. Accept remote SCRAM only from the other guest. Local socket trust is scoped to disposable, single-purpose VMs. A physical base backup streams to the standby over the private NIC.
2. Check streaming replication and ICMP in both directions. Disable the standby NIC. Require both probes to fail and the replication sender to disappear. Commit one 1,000-row batch on the primary while the standby still sees zero rows.
3. Evaluate an observation with the actual ha-check binary. Require both source_not_fenced and behind_fence. Re-enable the interface, wait until the rows are visible and require source_not_fenced to persist. Never elect a primary based on missed heartbeats.
4. Configure the active writer for remote_apply and one named synchronous standby. Check the actual synchronous state. Start two independent retrying clients on the standby VM. Each initially connects to the old primary. Confirm at least one acknowledged commit per client and observe a writer sleeping inside an open transaction.
5. Stop the primary VM abruptly. The controller must observe the QEMU process exit from SIGKILL. Check cluster identity, timeline, standby role, replay state and a recorded flush boundary before requesting promotion. Require the server to report that recovery has ended before routing writes locally.
6. Retry the same client and sequence key after ambiguous outcomes. Count an acknowledgement only after the command containing COMMIT succeeds. Complete three writes per client on the promoted database. Reconcile the contiguous per-client ranges and values, reject a duplicate insert and restart PostgreSQL. Reconcile again on timeline 2. Both guests must exit.

The controller is the sole fence authority for its own child processes. The CLI checks a supplied observation. A matching LSN is a lower bound. The final client ledger checks coverage of acknowledged application writes beyond that boundary. The experiment does not implement distributed leases, autonomous consensus or a production routing service.

## Verify recorded evidence

Use a trusted Linux CLI and Python 3.11 or later in an extracted copy. Verify the inventory before running commands that might create files. A source-only build can use the absolute path of the locally compiled executable.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 -IB scripts/partition_review.py > review.json
cmp review.json docs/partition-230.json
python3 -IB scripts/checkpoint_review.py
python3 -IB scripts/test_partition.py
```

The verifier authenticates the detached signatures before reading measurements. It requires one distinct image per major, one common signing authority, exact types, monotonic stage timings, both client identities and the expected ledger cardinality. It cannot establish the truth of a compromised recorder. Authenticate the public keys independently. The JSON exported from Dashboard → Recovery is a derived view.

The signed diagnostic checkpoint binds ten completed minute records per major and three separately signed first-round recovery drills. The checkpoint contains no final ledger reconciliation. Its review always sets daily_profile, admission and reconciled to false. See [replication and recovery](RECOVERY.md) for the separate 24-hour campaign.

## Build a private guest

Use a disposable staging root for each major. Keep real database files, SSH material, host configuration and credentials outside it. Prepare a matching Debian-style PostgreSQL installation under usr/lib/postgresql/MAJOR and usr/share/postgresql/MAJOR with initdb, postgres, pg_ctl, libpqwalreceiver, libpq, its loader and all runtime libraries, including the psql dependencies. The minimal passwd and group files must define postgres with UID and GID 999, home /tmp and shell /bin/sh. Provide a static BusyBox with sh, su, ip, ping, base64, timeout, stty and insmod.

The supplied helper targets a Linux kernel with built-in virtio PCI and matching XZ modules for failover, net_failover and virtio_net. Use cpio and xz on the host. The measured runs used a Debian cloud kernel with QEMU software emulation. A different kernel or packaging layout may require a different init image. Never boot an untrusted image with sensitive devices or host shares.

```sh
pg=17
sh ops/partition/build-image.sh "$pg" "$ROOTFS" "$BUSYBOX" "$MODULES" "$CLIENT_BIN" "guest-$pg.img"
python3 -IB scripts/partition_lab.py --pg "$pg" --image "guest-$pg.img" \
  --qemu "$QEMU" --firmware "$FIRMWARE" --bios "$BIOS" --kernel "$KERNEL" \
  --verifier "$PCP_BIN" > "pg$pg.json"
```

Use absolute paths to the QEMU binary, firmware directory, BIOS and kernel. Run as a regular user. The launcher allocates two CPUs and 900 MiB per guest. The private network uses documentation addresses 192.0.2.11 and 192.0.2.12. Run majors sequentially. Keep debug output private. A failed attempt produces no valid receipt. Sign only complete records with a separate lab authority. The release key must never sign experiments.

## Interpret timing

All durations use the controller's monotonic clock. Isolation starts after the interface is disabled and includes loss probes, the sender timeout, the disconnected write and candidate checks. Catch-up ends at the first observation of all 1,000 rows. First acknowledgement starts before VM termination and ends when the controller observes a successful client write to the new primary. It includes fencing, verification, promotion, client retry delays and polling. Both writers done includes the remaining work. These intervals overlap and should not be added.

The workers deliberately sleep for one second inside each remote transaction to create an observable in-flight window. There is a 15-second client command timeout. A slow reconnect can dominate application downtime even when promotion completes quickly. One trial per major has no statistical power for a version ranking. Use production-like load, independent failure domains, a quorum controller, real storage and an external observer before setting recovery objectives.
