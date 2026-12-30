"""Recompute signed paired calibration and verify the three Docker profiles."""
import json
from matrix_120 import cli, check
from test_gate import ROOT, PCP, call

STORE = ROOT / "calibration-recordings"
TRUST = ROOT / "keys/evidence-1.3.0.json"
PLANS = ROOT / "examples/calibration"
CASES = ("serial", "control", "index_loss", "delay", "isolated")
VERSIONS = ("16", "17", "18")


def location(pg, case, i):
    if case == "isolated":
        return STORE / ("isolated" + pg) / f"control-{i}"
    return STORE / ("native" + pg) / f"{case}-{i}"


def calibrate_args(pg, case):
    plan = "control" if case == "isolated" else case
    args = ["calibrate", "--pg", pg, "--plan", PLANS / (plan + ".json"), "--pubkey", TRUST]
    for i in range(1, 6):
        args += ["--run", location(pg, case, i)]
    return args


def inspect(folder):
    result = cli(0, "inspect", "--bundle", folder / "evidence.pcpe", "--sha256",
                 (folder / "manifest.sha256").read_text().strip(), "--pubkey", TRUST,
                 "--sig", folder / "evidence.sig")
    check(result["signature_verified"], "signature")
    a = result["analysis"]
    check(a["rollback"]["state"] == "verified", "inverse")
    check(len(a["profiles"]) == 12 and all(r["available"] for r in a["profiles"]), "coverage")
    return result


def run_group(pg, case):
    process = call(PCP, *calibrate_args(pg, case))
    check(process.returncode in (0, 1, 3) and process.stdout, "no calibration report")
    summary = json.loads(process.stdout)
    check(summary["exit"] == process.returncode and len(summary["manifests"]) == 5, "status")
    check(summary["identity"]["postgres"].startswith(pg + "."), "major")
    check(summary["identity"]["runtime"] is None, "runtime")
    check(set(summary["probes"]) == {"primary", "orders", "basket", "recent"}, "coverage")
    if case == "delay":
        check(summary["probes"]["orders"]["state"] == "regression" and summary["exit"] == 1,
              "induced regression")
    sensitivity = {}
    for floor in (2000, 5000, 10000):
        trial = call(PCP, *calibrate_args(pg, case), "--floor-us", str(floor))
        extra = json.loads(trial.stdout)
        check(extra["manifests"] == summary["manifests"] and extra["exit"] == trial.returncode, "sensitivity")
        sensitivity[str(floor)] = {k: row["state"] for k, row in extra["probes"].items()}
    examples = []
    for i in range(1, 6):
        doc = inspect(location(pg, case, i))
        check(summary["manifests"][i-1] == doc["manifest_sha256"], "pin")
        profiles = doc["analysis"]["profiles"]
        if case == "index_loss":
            check(any(p["probe"] == "basket" and p["index_to_seq"] for p in profiles), "lost index")
        examples.append(max(p["cost_ratio_bps"] for p in profiles))
    return dict(case=case, pg=pg, max_cost_ratios_bps=examples, report=summary, sensitivity=sensitivity)


def gate_args():
    args = ["gate", "--plan", PLANS/"index_loss.json", "--policy", PLANS/"review.json",
            "--require-pg18", "--require-schema-match", "--require-rollback", "--pubkey", TRUST]
    for pg in VERSIONS:
        folder = STORE / ("docker" + pg) / "index_loss"
        args += ["--pg"+pg, folder/"evidence.pcpe", "--pin"+pg, (folder/"manifest.sha256").read_text().strip(),
                 "--sig"+pg, folder/"evidence.sig"]
    return args


def docker():
    for pg in VERSIONS:
        result = inspect(STORE / ("docker"+pg) / "index_loss")
        check(result["docker"] and result["postgres"].startswith(pg+"."), "runtime")
    initial = inspect(STORE / "docker17/index_loss-initial")
    check(initial["recorded_verdict"] == "inconclusive" and initial["metrics"]["locks"]["unknown"],
          "uncertain observation")
    args = gate_args()
    for flag, filename in [("--pg17", "evidence.pcpe"), ("--sig17", "evidence.sig"), ("--pin17", "manifest.sha256")]:
        f = STORE / "docker17/index_loss-initial" / filename
        args[args.index(flag)+1] = f.read_text().strip() if flag == "--pin17" else f
    check(not cli(3, *args)["allow"], "uncertain evidence must block")
    clean = cli(0, *gate_args())
    denied = cli(1, *gate_args(), "--max-profile-cost-bps", "20000")
    check(clean["allow"] and not denied["allow"], "cost gate")
    check(all(r["analysis_findings"] == ["max_profile_cost_bps"] for r in denied["versions"]), "veto")
    return dict(case="docker", initial_pg17_pin=initial["manifest_sha256"], initial_pg17_exit=3, allow_without_cost_limit=True, allow_at_20000_bps=False,
                manifests=[r["manifest_sha256"] for r in denied["versions"]])


if __name__ == "__main__":
    for case in CASES:
        for pg in VERSIONS:
            print(json.dumps(run_group(pg, case), sort_keys=True))
    print(json.dumps(docker(), sort_keys=True))
