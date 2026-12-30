# Compound failover

## What this experiment measures

Three PostgreSQL servers and one client run in four Linux guests. Every guest boots its own kernel, and every server writes to its own ext4 disk. The client keeps writing while the controller injects twelve faults in a fixed order. Afterwards the reviewer rebuilds the longest interruption and the ledger from signed timestamps.

All four guests share one physical host and use software CPU emulation. The trials cover separate operating systems, disks and network links. They do not cover independent machines, racks, power supplies or data centers. A guest power loss discards the guest page cache, while the host page cache survives. Treat every duration as an upper bound for this lab and never as a production recovery objective.

## Limits set before the trials

The limits in `ops/failover-acceptance.json` were fixed before the first recorded trial. Each PostgreSQL major needs five complete trials with different fault seeds.

| Measure | Limit |
| --- | --- |
| Acknowledged writes missing after failover | 0 |
| Writes acknowledged without a standby | 0 |
| Interruption after an unplanned loss | 120 s |
| Interruption during a planned switchback | 60 s |
| Interruption while one component is degraded | 60 s |

The primary uses `synchronous_standby_names = 'ANY 1'` and `synchronous_commit = remote_apply`. A client receives an acknowledgement only after at least one standby has applied the change.

## Fault sequence

| Order | Fault | Expected effect |
| --- | --- | --- |
| 1 | None | Establish the baseline |
| 2 | Frames toward one standby are dropped | Writes continue through the other standby |
| 3 | Frames from that standby are dropped | Writes continue through the other standby |
| 4 | Ten percent loss and 50 ms delay between the primary and both standbys | Writes slow down |
| 5 | Both standby disks are throttled | Writes slow down |
| 6 | The primary loses both standbys | No write is acknowledged |
| 7 | The primary loses power during a partition | The stale standby is refused and the current one is promoted |
| 8 | The last standby loses power | No write is acknowledged until it returns |
| 9 | The old primary returns with a divergent row | The row is removed by pg_rewind before it rejoins |
| 10 | Planned switchback to the original primary | Writes pause during the role change |
| 11 | The primary disk is full | The oversized statement fails and the ledger survives |
| 12 | The primary loses power again | The most advanced standby is promoted |

Fencing is checked apart from promotion. The candidate must be rejected while the old primary is unfenced, even if it has every byte of WAL. The old primary restarts behind a network fence. The client guest confirms that it cannot connect to it. The fence opens only after that server has stopped for the rewind.

## Verify the recordings

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 -B scripts/failover_review.py > review.json
cmp review.json docs/failover-240.json
python3 -B scripts/test_failover.py
```

The reviewer requires all fifteen signed trials and rejects a missing, repeated or additional file. It recalculates each gap from the client timestamps. A gap belongs to the fault during which it ended. The first recorded trial showed that an interval crossing a fault boundary was counted for both faults, so this rule replaced the earlier one. The limits stayed the same, and all fifteen trials also pass under the earlier rule. The last acknowledged write of each client may have one newer key with an unknown outcome. Any other difference between the acknowledgements and the final rows fails the review.

## Run a fresh trial

Build a guest image for one major from trusted files. The host needs QEMU, cpio and a Linux kernel with virtio network, block and ext4 support. Run the lab as an unprivileged user with an empty private directory on a local disk.

```sh
sh ops/partition/build-image.sh 17 "$ROOTFS" "$BUSYBOX" "$MODULES" "$CLIENT_BIN" guest-17.img
python3 -IB scripts/failover_lab.py --pg 17 --seed 1701 --image guest-17.img \
  --qemu "$QEMU" --firmware "$FIRMWARE" --bios "$BIOS" --kernel "$KERNEL" \
  --scratch "$PRIVATE_DISK" --verifier "$PCP_BIN" > pg17-1.json
```

One trial takes about four minutes with software emulation. Sign only complete records, using a separate lab key.

## Lessons from development

- **Flush edited configuration.** After a power loss, lines appended to `postgresql.conf` without a flush came back as zero bytes and the server refused to start. Flush the file and its directory before relying on a setting.
- **Run a checkpoint before a rewind.** The control file of a new primary keeps the old timeline until the first checkpoint. `pg_rewind` compares that value and can decide that no rewind is needed.
- **Retries must write.** Repeating an insert with `ON CONFLICT DO NOTHING` can return success without waiting for a standby. The lab client updates the row on retry, so the retry itself needs a quorum.
- **Treat a cancelled wait as unknown.** Cancelling a statement that waits for a standby leaves the change committed locally and returns a warning. Do not count it as acknowledged or as rolled back.

## Remaining work before production use

Repeat the sequence on at least three machines with independent power, network and storage. Use a real leader election system, a hardware or hypervisor fence and an external observer. Neither this lab nor `ha-check` elects a primary, moves an address or routes clients.
