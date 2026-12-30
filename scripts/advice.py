"""Explain a pinned, signed rehearsal without executing or printing submitted SQL."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get("PCP_BIN",ROOT/"bin/pgchangeproof"))


def recommendations(doc):
    metrics, policy = doc["metrics"],doc["policy"]
    analysis = doc.get("analysis") or {}
    journal = metrics.get("journal_summary") or {}
    factors = {f["rule"] for f in analysis.get("risk",{}).get("factors",[])}
    findings = []

    def add(code, priority, reason, action):
        findings.append(dict(code=code,priority=priority,reason=reason,action=action))

    state = doc.get("migration_sqlstate")
    if journal.get("failure_step") and journal.get("committed"):
        add("PARTIAL_COMMIT","high","Earlier steps committed before the failure.",
            "Inventory committed effects and validate a compensating migration before retrying.")
    if state == "23502":
        add("NULL_CONSTRAINT","high","PostgreSQL rejected a null in a required column.",
            "Check existing nulls and concurrent writes. Backfill approved values and verify the constraint before enforcement.")
    elif state:
        add("MIGRATION_FAILED","high","The migration returned a SQLSTATE error.",
            "Review the failed step and its transaction boundary before testing a corrected migration.")
    if metrics["protected_rows_changed"] or (not state and metrics["contracts_passed"] < metrics["contracts_total"]):
        add("DATA_CONTRACT","high","Protected rows or required invariants did not match.",
            "Reconcile affected rows against the reference snapshot and recheck each data contract.")
    if analysis.get("drift",{}).get("expected_match") is False:
        add("SCHEMA_DRIFT","high","The recorded catalog differs from the approved target.",
            "Review the catalog diff and verify the target schema before accepting a new digest.")
    if analysis.get("plan",{}).get("index_to_seq"):
        add("PLAN_SCAN","high","A measured lookup changed from index access to a sequential scan.",
            "Inspect selectivity and index coverage on representative data. Compare repeated executions before removing the original index.")
    rollback = analysis.get("rollback",{}).get("state")
    if rollback in ("failed","residual","inverse_error"):
        add("RECOVERY_FAILED","high","The recorded inverse did not restore the expected state.",
            "Correct the inverse and test schema, row and plan recovery from a fresh restore.")
    wait = metrics["locks"]
    if wait["max_wait_us"] > policy["max_wait_ms"]*1000 or "exclusive_lock_ddl" in factors:
        add("LOCK_BUDGET","medium","An exclusive DDL pattern or a lock-budget breach was recorded.",
            "Keep the exclusive section short. Set a bounded lock timeout and rehearse with concurrent readers.")
    if "inverse_untested" in factors:
        add("INVERSE_UNTESTED","review","Inverse recovery was not exercised.",
            "Rehearse an inverse against a disposable restore and verify protected rows.")
    if not state:
        post, before = metrics["post_p95_us"], metrics["baseline_p95_us"]
        counts = metrics["window_counts"]
        if wait["unknown"] or min(counts["post"],counts["baseline"]) < policy["min_samples"] or None in (post,before):
            add("INCOMPLETE_SIGNAL","review","Telemetry is incomplete.",
                "Repeat with sufficient baseline and post samples and a working lock observer.")
        elif post > policy["max_post_p95_us"] or (post-before > 1000 and 5*post>6*before):
            add("CHECK_P95","review","One rehearsal exceeded the p95 budget or screening threshold.",
                "Compare repeated paired runs before attributing the change to the migration.")
    return sorted(findings,key=lambda item:("high","medium","review").index(item["priority"]))


def inspect(cli, folder, pubkey, pin):
    if not re.fullmatch("[0-9a-f]{64}",pin):
        raise ValueError("pin")
    result = subprocess.run([cli,"inspect","--bundle",folder/"evidence.pcpe","--sig",folder/"evidence.sig",
                             "--sha256",pin,"--pubkey",pubkey],check=True,timeout=60,capture_output=True)
    doc = json.loads(result.stdout)
    if doc["signature_verified"] is not True or doc["manifest_sha256"] != pin:
        raise ValueError("signature")
    return dict(schema="pgchangeproof.advice/1",admission=False,archive=doc["archive_sha256"],
                postgres=doc["postgres"],recorded_verdict=doc["recorded_verdict"],
                signer=doc["signer_key_id"],advice=recommendations(doc))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verifier",type=Path,default=CLI)
    parser.add_argument("--record",type=Path,required=True)
    parser.add_argument("--pubkey",type=Path,required=True)
    parser.add_argument("--sha256",required=True)
    a=parser.parse_args()
    try:
        print(json.dumps(inspect(a.verifier,a.record,a.pubkey,a.sha256),indent=2))
    except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError):
        parser.exit(3,"Cannot verify this record. No recommendations issued.\n")
