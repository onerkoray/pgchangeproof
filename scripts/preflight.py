"""Unified pre-release quality gate for the current PgChangeProof version.
Runs formatting, clippy, Rust workspace tests, 88 historical M1-M3 compatibility checks,
M4 gate tests, M5 signing/SBOM/release tests, M6 inspect & OSS readiness tests,
SQL lint, keyring rotation, checksum, signed workload replay and workflow checks.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def sanitized(text):
    text = text.replace("\r\n", "\n")
    if os.environ.get("CARGO_TARGET_DIR"):
        text = text.replace(os.environ["CARGO_TARGET_DIR"],"target")
    for path in [ROOT,ROOT.parent,Path.home()]:
        for marker in (str(path),path.as_posix()):
            text = text.replace(marker,"<workspace>")
    text = re.sub(r"(?i)(?:[a-z]:[\\/]+users[\\/]+|/(?:users|home|workspace)/)[^\s]+","<local>",text)
    return re.sub(r"[\w.+-]{1,64}@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", "<email>", text)


def run_step(name, cmd, env=None, log_path=None):
    res = subprocess.run([str(c) for c in cmd], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    combined = sanitized((res.stdout or "") + (res.stderr or ""))
    if log_path is not None:
        log_path.write_bytes(combined.replace("\r\n", "\n").encode("utf-8"))
    ok = res.returncode == 0
    print(f"[{'PASS' if ok else 'FAIL'}] {name} (exit={res.returncode})", flush=True)
    if not ok:
        print(combined[-2000:], file=sys.stderr, flush=True)
    return {
        "name": name,
        "ok": ok,
        "exit_code": res.returncode,
        "log": str(log_path.relative_to(ROOT)).replace("\\", "/") if log_path else None,
        "log_sha256": hashlib.sha256(log_path.read_bytes()).hexdigest() if log_path and log_path.is_file() else None,
    }


def workflow_audit():
    wfs = sorted((ROOT / ".github/workflows").glob("*.yml"))
    details = []
    ok = len(wfs) >= 4
    for wf in wfs:
        txt = wf.read_text(encoding="utf-8")
        uses = re.findall(r"uses:\s*([^\s#]+)", txt)
        unpinned = [u for u in uses if not re.search(r"@[0-9a-f]{40}$", u)]
        has_prt = "pull_request_target" in txt
        has_ro = bool(re.search(r"(?m)^permissions:\s*\n\s+contents:\s*read\b", txt))
        checkouts = txt.count("actions/checkout@")
        persist_false = txt.count("persist-credentials: false")
        item_ok = (len(uses) > 0 and not unpinned and not has_prt and has_ro and checkouts == persist_false)
        if not item_ok:
            ok = False
        details.append({
            "workflow": wf.name,
            "uses_count": len(uses),
            "unpinned": unpinned,
            "pull_request_target": has_prt,
            "contents_read_only": has_ro,
            "checkouts_persist_false": f"{persist_false}/{checkouts}",
            "ok": item_ok,
        })
    print(f"[{'PASS' if ok else 'FAIL'}] GitHub workflow supply-chain audit ({len(wfs)} files)", flush=True)
    return {"name": "workflow_audit", "ok": ok, "exit_code": 0 if ok else 1, "details": details}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--skip-cargo", action="store_true")
    args = parser.parse_args()

    DOCS.mkdir(exist_ok=True)
    cargo_toml = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))
    version = cargo_toml["workspace"]["package"]["version"]
    toolchain = os.environ.get("PCP_CARGO_TOOLCHAIN", "")
    cargo_prefix = ["cargo", toolchain] if toolchain else ["cargo"]
    default_bin = ROOT / ("target/release/pgchangeproof.exe" if os.name == "nt" else "target/release/pgchangeproof")
    if not default_bin.is_file():
        default_bin = ROOT / ("bin/pgchangeproof.exe" if os.name == "nt" else "bin/pgchangeproof")
    pcp_bin = str(Path(os.environ.get("PCP_BIN", default_bin)).resolve())
    env = dict(os.environ, PCP_BIN=pcp_bin)

    steps = []
    if not args.skip_cargo:
        steps.append(run_step("cargo_fmt", ["cargo", "fmt", "--all", "--check"], env=env))
        steps.append(run_step(
            "cargo_clippy",
            [*cargo_prefix, "clippy", "--workspace", "--all-targets", "--offline", "--locked", "--", "-D", "warnings"],
            env=env,
        ))
        steps.append(run_step(
            "cargo_test",
            [*cargo_prefix, "test", "--workspace", "--offline", "--locked"],
            env=env,
            log_path=DOCS / "v1-rust-tests.txt",
        ))

    # 88 historical M1-M3 compatibility checks (10 foundation + 36 migration + 30 workload + 12 portable evidence)
    compat_chunks = []
    compat_ok = True
    compat_cmds = [
        ("m1-pg16", [sys.executable, "scripts/test_lab.py", "--offline", "--pg", "16", "--binary", pcp_bin]),
        ("m1-pg17", [sys.executable, "scripts/test_lab.py", "--offline", "--pg", "17", "--binary", pcp_bin]),
        ("m2-mig-docker-16", [sys.executable, "scripts/test_migrations.py", "--pg", "16", "--binary", pcp_bin]),
        ("m2-mig-native-16", [sys.executable, "scripts/test_migrations.py", "--pg", "16", "--native-evidence", "--binary", pcp_bin]),
        ("m2-mig-docker-17", [sys.executable, "scripts/test_migrations.py", "--pg", "17", "--binary", pcp_bin]),
        ("m2-mig-native-17", [sys.executable, "scripts/test_migrations.py", "--pg", "17", "--native-evidence", "--binary", pcp_bin]),
        ("m2-work-16", [sys.executable, "scripts/test_workload.py", "--pg", "16", "--binary", pcp_bin]),
        ("m2-work-17", [sys.executable, "scripts/test_workload.py", "--pg", "17", "--binary", pcp_bin]),
        ("m3-ev-16", [sys.executable, "scripts/test_evidence.py", "--pg", "16", "--binary", pcp_bin]),
        ("m3-ev-17", [sys.executable, "scripts/test_evidence.py", "--pg", "17", "--binary", pcp_bin]),
    ]
    for label, cmd in compat_cmds:
        res = subprocess.run([str(c) for c in cmd], cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        ok = res.returncode == 0
        if not ok:
            compat_ok = False
        compat_chunks.append(sanitized(f"=== {label} (exit={res.returncode}) ===\n{res.stdout}{res.stderr}"))
        print(f"[{'PASS' if ok else 'FAIL'}] compat:{label} (exit={res.returncode})", flush=True)
    compat_log = DOCS / "v1-compatibility.txt"
    compat_log.write_bytes("\n".join(compat_chunks).replace("\r\n", "\n").encode("utf-8"))
    steps.append({
        "name": "compatibility_88",
        "ok": compat_ok,
        "exit_code": 0 if compat_ok else 1,
        "log": "docs/v1-compatibility.txt",
        "log_sha256": hashlib.sha256(compat_log.read_bytes()).hexdigest(),
    })

    steps.append(run_step("m4_gate", [sys.executable, "scripts/test_gate.py"], env=env, log_path=DOCS / "v1-gate-tests.txt"))
    steps.append(run_step("m5_signing", [sys.executable, "scripts/test_signing.py"], env=env, log_path=DOCS / "v1-signing-tests.txt"))
    steps.append(run_step("m5_sbom", [sys.executable, "scripts/test_sbom.py"], env=env, log_path=DOCS / "v1-sbom-tests.txt"))
    steps.append(run_step("m5_release", [sys.executable, "scripts/test_release.py"], env=env, log_path=DOCS / "v1-release-tests.txt"))
    steps.append(run_step("m6_inspect", [sys.executable, "scripts/test_inspect.py"], env=env, log_path=DOCS / "v1-inspect-tests.txt"))
    steps.append(run_step("m6_oss_readiness", [sys.executable, "scripts/test_oss_readiness.py"], env=env, log_path=DOCS / "v1-oss-tests.txt"))
    steps.append(run_step("v1_lint", [sys.executable, "scripts/test_lint.py"], env=env, log_path=DOCS / "v1-lint-tests.txt"))
    steps.append(run_step("v1_keyring_and_sums", [sys.executable, "scripts/test_keyring_and_sums.py"], env=env, log_path=DOCS / "v1-keyring-tests.txt"))
    steps.append(run_step("signed_delivery", [sys.executable, "scripts/test_delivery.py"], env=env, log_path=DOCS / "v1-delivery-tests.txt"))
    steps.append(run_step("signed_live_replay", [sys.executable, "scripts/live_matrix.py"], env=env, log_path=DOCS / "v1-live-matrix.jsonl"))
    steps.append(run_step("pg18_migrations", [sys.executable,"scripts/test_migrations.py","--pg","18",
                          "--binary",pcp_bin,"--native-evidence"],env=env,log_path=DOCS/"pg18-migrations.txt"))
    steps.append(run_step("three_major_replay", [sys.executable,"scripts/matrix_110.py"],env=env,log_path=DOCS/"matrix-110.jsonl"))
    steps.append(run_step("release_controls", [sys.executable,"scripts/test_110.py"],env=env,log_path=DOCS/"release-controls.txt"))
    steps.append(run_step("analysis_matrix", [sys.executable,"scripts/matrix_120.py"],env=env,log_path=DOCS/"matrix-120.jsonl"))
    steps.append(run_step("analysis_controls", [sys.executable,"scripts/test_analysis.py"],env=env,log_path=DOCS/"analysis-controls.txt"))
    steps.append(run_step("calibration_matrix", [sys.executable,"scripts/matrix_130.py"],env=env,log_path=DOCS/"matrix-130.jsonl"))
    steps.append(run_step("calibration_controls", [sys.executable,"scripts/test_calibration.py"],env=env,log_path=DOCS/"calibration-controls.txt"))
    steps.append(run_step("qualification_matrix", [sys.executable,"scripts/matrix_140.py"],env=env,log_path=DOCS/"matrix-140.jsonl"))
    steps.append(run_step("site_matrix", [sys.executable,"scripts/matrix_150.py"],env=env,log_path=DOCS/"matrix-150.jsonl"))
    steps.append(run_step("history_matrix", [sys.executable,"scripts/matrix_160.py"],env=env,log_path=DOCS/"matrix-160.jsonl"))
    steps.append(run_step("stress_release_matrix", [sys.executable,"scripts/matrix_170.py"],env=env,log_path=DOCS/"matrix-170.jsonl"))
    steps.append(run_step("contention_matrix", [sys.executable,"scripts/matrix_180.py"],env=env,log_path=DOCS/"matrix-180.jsonl"))
    steps.append(run_step("endurance_matrix", [sys.executable,"scripts/matrix_190.py"],env=env,log_path=DOCS/"matrix-190.jsonl"))
    steps.append(run_step("recovery_matrix", [sys.executable,"scripts/matrix_200.py"],env=env,log_path=DOCS/"matrix-200.jsonl"))
    steps.append(run_step("ha_matrix",[sys.executable,"scripts/matrix_210.py"],env=env,log_path=DOCS/"matrix-210.jsonl"))
    steps.append(run_step("ha_replay",[sys.executable,"scripts/ha_review.py"],env=env,log_path=DOCS/"ha-210.json"))
    steps.append(run_step("ha_controls",[sys.executable,"scripts/test_ha.py"],env=env,log_path=DOCS/"ha-controls.txt"))
    steps.append(run_step("partition_matrix",[sys.executable,"scripts/matrix_220.py"],env=env,log_path=DOCS/"matrix-220.jsonl"))
    steps.append(run_step("partition_replay",[sys.executable,"scripts/partition_review.py"],env=env,log_path=DOCS/"partition-230.json"))
    steps.append(run_step("partition_controls",[sys.executable,"scripts/test_partition.py"],env=env,log_path=DOCS/"partition-controls.txt"))
    steps.append(run_step("quorum_matrix",[sys.executable,"scripts/matrix_230.py"],env=env,log_path=DOCS/"matrix-230.jsonl"))
    steps.append(run_step("quorum_replay",[sys.executable,"scripts/quorum_review.py"],env=env,log_path=DOCS/"quorum-230.json"))
    steps.append(run_step("quorum_controls",[sys.executable,"scripts/test_quorum.py"],env=env,log_path=DOCS/"quorum-controls.txt"))
    steps.append(run_step("release_matrix",[sys.executable,"scripts/matrix_240.py"],env=env,log_path=DOCS/"matrix-240.jsonl"))
    steps.append(run_step("failover_replay",[sys.executable,"scripts/failover_review.py"],env=env,log_path=DOCS/"failover-240.json"))
    steps.append(run_step("failover_controls",[sys.executable,"scripts/test_failover.py"],env=env,log_path=DOCS/"failover-controls.txt"))
    steps.append(run_step("acceptance_controls",[sys.executable,"scripts/test_acceptance.py"],env=env,log_path=DOCS/"acceptance-controls.txt"))
    daily = (ROOT/"daily-240/soak/set.json.sig").is_file()
    steps.append(run_step("recovery_replay", [sys.executable,"scripts/recovery_review.py"],env=env,log_path=DOCS/("recovery-240.json" if daily else "daily-pending.txt")))
    steps.append(run_step("daily_assessment", [sys.executable,"scripts/daily_assess.py"],env=env,log_path=DOCS/("daily-240.json" if daily else "assessment-pending.txt")))
    steps.append(run_step("recovery_controls", [sys.executable,"scripts/test_recovery.py"],env=env,log_path=DOCS/"recovery-controls.txt"))
    steps.append(run_step("endurance_replay", [sys.executable,"scripts/endurance_review.py"],env=env,log_path=DOCS/"endurance-190.json"))
    steps.append(run_step("endurance_controls", [sys.executable,"scripts/test_endurance.py"],env=env,log_path=DOCS/"endurance-controls.txt"))
    steps.append(run_step("contention_replay", [sys.executable,"scripts/contention_review.py"],env=env,log_path=DOCS/"contention-180.json"))
    steps.append(run_step("contention_controls", [sys.executable,"scripts/test_contention.py"],env=env,log_path=DOCS/"contention-controls.txt"))
    steps.append(run_step("qualification_controls", [sys.executable,"scripts/test_qualification.py"],env=env,log_path=DOCS/"qualification-controls.txt"))
    steps.append(run_step("history_controls", [sys.executable,"scripts/test_history.py"],env=env,log_path=DOCS/"history-controls.txt"))
    steps.append(run_step("stress_replay", [sys.executable,"scripts/stress_review.py"],env=env,log_path=DOCS/"stress-170.json"))
    steps.append(run_step("stress_controls", [sys.executable,"scripts/test_stress.py"],env=env,log_path=DOCS/"stress-controls.txt"))
    steps.append(workflow_audit())

    all_ok = all(s["ok"] for s in steps)
    summary = {
        "schema": "pgchangeproof.preflight/1",
        "version": version,
        "platform": sys.platform,
        "binary": os.path.basename(pcp_bin),
        "binary_sha256": hashlib.sha256(Path(pcp_bin).read_bytes()).hexdigest() if Path(pcp_bin).is_file() else None,
        "passed": all_ok,
        "steps_passed": sum(1 for s in steps if s["ok"]),
        "steps_total": len(steps),
        "steps": steps,
    }
    (DOCS / "v1-preflight.json").write_bytes((json.dumps(summary, indent=2) + "\n").encode("utf-8"))
    print(f"\nPreflight summary: {summary['steps_passed']}/{summary['steps_total']} passed -> {'OK' if all_ok else 'FAILED'}")
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
