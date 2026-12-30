# M2 operating notes

## Experiment

The CLI stages reviewed SQL in memory. The input digest hashes the concatenation of lowercase SHA-256 hex strings of the exact plan, fixture, probe, ordered migrations, ordered baseline assertions and any explicit after-files. Two independent initdb clusters each listen on an allocated IPv4 loopback port. One holds base and restored. The second holds candidate. Both share a worker container, its network namespace and its resource budget. Bootstrap, builder and reader roles use separate randomly generated SCRAM passwords. Bootstrap administrators create three databases in total. The non-superuser builder creates the synthetic base. pg_dump creates a custom archive. pg_restore loads the candidate from that archive. A preflight trueup comparison checks the selected nonempty table and column list before migration. The runner analyzes both databases before baseline measurement.

For legacy plans a single prepared reader uses a deterministic integer sequence. The steady windows exclude ten warm-up reads each. A barrier waits for an observer sample and a successful reader query before the writer starts the transaction. The during window includes this lead-in and any outstanding read. The observer samples the reader's blocker and wait timestamp roughly every 10 ms. The timing of individual waits is approximate. The gate blocks on an observed wait above budget. Excessive poll gaps over 250 ms, unknown wait timestamps and inadequate samples prevent a pass. Very short migrations may finish between polls.

The reader submits requests sequentially with a 2 ms pause during migration. A stall reduces the number of issued requests. A single slow query can occur in a short window without enough samples to calculate p95. The during rule checks successful reader activity and errors. Only steady windows require enough samples for nearest-rank p95. The post budget is absolute. Baseline timing is reported for context. No extrapolation to full workloads is supported.

After a commit, the CLI checks assertions, runs trueup and compares the preselected table. The default trueup profile is appropriate for this integer fixture. Other types can be normalized, so validate the profile before broader use. The restoration check always imports the original dump into a third database and reruns baseline assertions and row equality. This checks the fixture, not a production backup or an inverse migration. SQL errors with a PostgreSQL SQLSTATE become migration failures. Unavailable transport, missing tools and teardown failures block publication. Successful cleanup precedes final bundle publication.

## Docker execution

The controller checks the plan, sweeps abandoned leases, acquires a new locked lease and creates a worker. Each invocation uses a new 128-bit random run ID. The host streams up to 8 MiB of serialized inputs through standard input. Docker runs a local image by exact ID with no pull, published ports, bind mounts or socket inside the worker. The worker requires UID 999, zero effective capabilities, no new privileges, read-only root, a restricted tmpfs and loopback as the sole interface. The controller checks the matching run ID, image ID, version, input digest, sampling target, policy and limits on return. Unavailable Docker never triggers a native run.

| Option | Default | Allowed |
|---|---:|---:|
| --cpu-millis | 2000 | 250 to 8000 |
| --memory-mib | 1024 | 512 to 8192 |
| --pids | 96 | 48 to 512 |
| --tmp-mib | 512 | 256 to 4096 and at least 192 MiB below RAM |
| --deadline-s | 300 | 1 to 1800 |

The worker checks cpu.max, memory.max, pids.max and /proc/mounts before database startup. /tmp is noexec, nosuid and nodev. Shared memory is limited to 64 MiB. Docker receives equal memory and memory-swap values. Swap enforcement depends on the host and is outside the receipt. Limits apply per run. The caller controls aggregate concurrency. The worker deadline covers docker start and attached execution. Creation has a separate 60 second budget and individual control operations allow 45 seconds each. Store the local image ID returned by the builder. A new import may have a different ID.

## Recovery

Docker auto-removal and the worker timer are the first line of cleanup. The controller checks for a surviving container by exact name and label, compares the full ID once recorded, removes it if needed and confirms absence before publishing. A mismatch or unavailable daemon blocks publication. Exit 4 indicates an operational failure. Preserve the private HOME and retry cleanup against the same daemon. Avoid global prune commands.

A normal stop or handled interruption runs teardown. A forced host kill can leave a worker and a lease in ~/.pgchangeproof-m1. The next docker command or an explicit cleanup sweeps unlocked leases. Active locked leases and unrelated containers are skipped. A kill during creation, lost local state, daemon restart, changed labels or a host crash may require manual reconciliation. Never reuse HOME across Docker daemons. Images and published evidence are retained.

## Limits and trust

- Use reviewed synthetic SQL in a disposable environment. The native run command starts processes directly. Only docker enforces the container controls. Neither mode is designed for untrusted pull requests. Docker administrator access, local tools, image contents and the host account must be trusted.
- No production DSN is accepted. Loopback uses SCRAM without TLS. Ephemeral credentials are passed to child tools. Input and output may include sensitive identifiers. Keep real data outside the fixture. Only locally generated custom dumps are restored. External archives, object allowlisting and signed fixture provenance are outside this build.
- The leading verb guard has limited scope. The extended protocol executes a single statement per migration entry. Fixture creation uses a trusted SQL batch. Review SQL, extensions, permissions and assertions manually.
- Evidence hashes establish consistency. Check the manifest digest against an independent source to detect wholesale replacement. No publisher signature is supplied.
- One protected table is covered. The legacy plans use one reader. Plan version 2 supports 1 to 8 readers. See WORKLOAD.md. A restored fixture checks original data availability. The M2 journal records transaction rollback and independent post-error observations. No inverse migration is generated or run.
