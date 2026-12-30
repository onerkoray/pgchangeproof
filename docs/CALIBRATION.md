# Execution profiles and performance calibration

## A repeatable comparison

Use the primary account lookup as a reference. Inspect the order count and recent orders probes as well. Dropping an index used by these probes can leave the primary lookup unchanged. The separate delay case changes elapsed time without changing the plan. Review the two kinds of evidence independently.

In a verified full extraction, set the CLI path. In a source tree, build with Cargo first and set PCP_BIN to the trusted release executable.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 scripts/matrix_130.py
python3 scripts/test_calibration.py

set -- calibrate --pg 17 --plan examples/calibration/index_loss.json \
  --pubkey keys/evidence-1.3.0.json
for i in 1 2 3 4 5; do
  set -- "$@" --run "calibration-recordings/native17/index_loss-$i"
done
"$PCP_BIN" "$@"
```

The last command returns 1 for the recorded regression. The signed matrix uses a synthetic fixture with 1,000 accounts and 15,000 orders. The workload uses seed 42 and a fixed budget of 120 requests per probe in each steady window. Every probe returns one bigint. Each client warms each query before the timed window. An independent control database supplies the baseline. A restored candidate supplies the post-migration window. The migration window is observed separately. Its variable-size sample never enters the paired latency estimator.

## Measurement contract

Profile execution is opt-in for plan version 2. The additional configuration is a sorted, unique list of one to three parameter keys. An empty or absent list keeps the legacy estimate-only behavior. Up to four probes times three slots times two sides gives 24 extra executions per successful rehearsal.

```json
{
  "profile_keys": [1, 500, 1000]
}
```

Place that property inside the workload object. Inspect [the complete plan](../examples/calibration/index_loss.json) before execution. Plans, fixture and probe files are covered by the input digest. Only the probe ID and zero-based slot appear in the profile. Do not put sensitive values in probe IDs.

The candidate is analyzed before the baseline and profiled again after the steady post window, before inverse SQL. Each profile uses a fresh probe session with a read-only transaction and a statement timeout capped at four seconds. The engine requests EXPLAIN ANALYZE with JSON output, BUFFERS enabled and TIMING and SUMMARY disabled. This executes the SELECT. Each result is limited to 1 MiB, 256 nodes and depth 32. Failures leave a missing observation. An enabled profile ceiling blocks incomplete evidence.

The CLI retains an ordered tree, estimated rows and actual rows per loop in thousandths, loop counts, shared hits and reads, temporary writes and launched workers. It compares strategy, physical join sequence, sort count, access paths, block traffic and cost. Inclusive buffer totals come from the root, avoiding double counting. A shared block access may be a cache hit. Ratios use 10,000 basis points for equality, rounded down. A zero denominator has no ratio. The maximum row error is the larger of estimated over actual and actual over estimated, flooring each operand at one row. Unexecuted nodes are skipped. LIMIT can stop an inner scan early, so a large ratio alone cannot diagnose poor statistics. The lost-index flag is a same-relation heuristic and can miss bitmap transitions. Inspect the tree as well.

The review/1 score remains compatible with the original primary-probe rules. The independent gate option `--max-profile-cost-bps` inspects every sampled slot. Exceeding the limit on any version vetoes admission. An unchanged estimate cannot certify measured performance. See [the executable three-way example](../scripts/matrix_130.py) and [its independent policy](../examples/calibration/review.json). The default repository PR fixture has no measured profiles. Enable this control only after deploying a reviewed workload plan.

## Calibration contract

Run three to 31 independent signed pairs with the same plan, PostgreSQL patch version, runtime class, engine and signer. Docker runs must also match image and runtime settings apart from unique run IDs. The CLI verifies every signature, pin, input binding and policy. It rejects repeated manifest pins, duplicate Docker runs, incomplete profile sets, inconclusive recorded checks and incomplete steady windows. Independent trial selection still requires reviewer oversight. A signer can select unrepresentative runs. Keep the original trial schedule.

For each query independently, compute nearest-rank p50, p95 and p99 for each window. The reported baseline and post arrays are medians of the per-run ranks. The paired change is the median of the individual post-minus-baseline p95 differences. Subtracting the two displayed marginal medians can give another number.

1. Set the application tolerance to the larger of the absolute floor (default 1,000 microseconds) and the rounded-up relative allowance (default 2,000 basis points of median baseline p95).
2. Compute the median absolute deviation (MAD) of baseline p95 and paired changes. The noise allowance is three times the larger MAD. Even-sized medians use integer averaging toward zero.
3. Use the larger of tolerance and noise allowance as the threshold. A regression requires the paired median and at least two thirds of individual changes to exceed that threshold strictly.
4. Mark the series unstable when no sustained regression was found but noise exceeds tolerance, the median exceeds tolerance or any change exceeds the threshold. Otherwise mark it within tolerance. A recorded failure retains veto power.

| Exit | Meaning |
|---|---|
| 0 | All probes within tolerance and no recorded failure |
| 1 | Sustained regression or original policy failure |
| 2 | Invalid invocation, profile plan or repetition count |
| 3 | Unstable measurements or unusable evidence. Only completed comparisons emit a report. |

Calibration is diagnostic. Never use exit 0 to authorize a merge. The absolute floor must come from an application budget. The included sensitivity sweep repeats the calculation at 2, 5 and 10 ms on the same signed trials. A looser threshold may hide real regressions. These small samples do not establish a statistical confidence level or a production SLO.

## Fresh rehearsals

Use isolated disposable clusters. Provide matching PostgreSQL binaries and trueup 0.8.2 on PATH for native diagnostics, or supply a reviewed immutable local worker image ID in place of native-lab.

```sh
mkdir -p runs
sh scripts/rehearse_calibration.sh 17 native-lab runs/fresh17 5
```

The script reverses scenario order on even rounds. Keep each output directory new. Review and sign the generated PCPEV01 archives with an external lab key and the original manifest pins before calibration. Never substitute fixture trust for deployment trust. Use the [release procedure](RELEASE.md) for distribution.

For the separate control experiment run only control.json five times per server, one major at a time. For Docker plan verification use ci/rehearse.sh with index_loss.json once per major. The Docker receipts are a coverage check. They do not supply the repeated native latency series. For production calibration, use representative hardware, application keys, concurrency, data distributions, statistics and a longer trial series. Compare multiple run orders and keep failures as well as successful repeats.
