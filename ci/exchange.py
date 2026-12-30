"""Bind each GitHub artifact to a specific job and verify all in a fresh runner.
Supports optional Ed25519 producer signing via PCP_SIGN_KEY (seal) and PCP_SIGN_PUBKEY (admit).
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DIGEST = r"[0-9a-f]{64}"


def require(value):
    if not value:
        raise ValueError("invalid delivery")


def read(path, limit):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= limit)
    return path.read_bytes()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def event_identity(data):
    """Preserve the merge commit and source head separately, without any author data."""
    event = os.environ["GITHUB_EVENT_NAME"]
    payload = json.loads(read(Path(os.environ["GITHUB_EVENT_PATH"]), 26 * 1024**2))
    require(isinstance(payload, dict) and payload["repository"]["full_name"] == data["repository"])
    if event == "pull_request":
        require(payload["action"] in {"opened","synchronize","reopened","ready_for_review","edited"})
        pr = payload["pull_request"]
        require(pr["base"]["sha"] == data["base"])
        require(type(pr["number"]) is int and pr["number"] > 0)
        require(re.fullmatch("[0-9a-f]{40}", pr["head"]["sha"]))
        require(payload.get("number", pr["number"]) == pr["number"])
        return dict(event=event, change=pr["number"], head=pr["head"]["sha"])
    if event == "merge_group":
        group = payload["merge_group"]
        require(payload["action"] == "checks_requested")
        require(group["base_sha"] == data["base"] and group["head_sha"] == data["commit"])
        return dict(event=event, change=None, head=data["commit"])
    require(event == "workflow_dispatch" and data["base"] == data["commit"])
    return dict(event=event, change=None, head=data["commit"])


def context():
    env = os.environ
    keys = {"repository": ("GITHUB_REPOSITORY", r"[\w.-]+/[\w.-]+"),
            "commit": ("GITHUB_SHA", r"[0-9a-f]{40}"),
            "base": ("PCP_BASE", r"[0-9a-f]{40}"),
            "run": ("GITHUB_RUN_ID", r"[1-9][0-9]*"),
            "attempt": ("GITHUB_RUN_ATTEMPT", r"[1-9][0-9]*")}
    data = {}
    for name, (key, pattern) in keys.items():
        value = env[key]
        require(re.fullmatch(pattern, value, re.ASCII))
        data[name] = value
    bound = env.get("PCP_EVENT_BOUND", "0")
    require(bound in ("0", "1"))
    if bound == "1":
        data["trigger"] = event_identity(data)
    return data


def controls():
    flags = {
        "PCP_REQUIRE_18": "--require-pg18",
        "PCP_REQUIRE_SCHEMA_MATCH": "--require-schema-match",
        "PCP_REQUIRE_ROLLBACK": "--require-rollback",
        "PCP_REQUIRE_CURRENT": "--require-current-engine"
    }
    result = []
    for option, flag in flags.items():
        value = os.environ.get(option, "0")
        require(value in ("0", "1"))
        if value == "1":
            result.append(flag)
    for option, flag, maximum in [("PCP_MAX_RISK", "--max-risk", 100),
                                   ("PCP_MAX_PROFILE_COST_BPS", "--max-profile-cost-bps", 4294967295)]:
        value = os.environ.get(option)
        if value is not None:
            require(re.fullmatch(r"0|[1-9][0-9]{0,9}", value) and int(value) <= maximum)
            result.extend([flag, value])
    return result


def require_signing(signed):
    mode = os.environ.get("PCP_REQUIRE_SIGNATURES", "0")
    require(mode == "0" or (mode == "1" and signed))


def envelope(folder, pg, received, signed=False):
    require(pg in ("16", "17", "18") and not folder.is_symlink())
    files = {"manifest.sha256", "evidence.pcpe"}
    if signed:
        files.add("evidence.sig")
    if received:
        files.add("receipt.json")
        if signed:
            files.add("receipt.sig")
    require({p.name for p in folder.iterdir()} == files)
    pin = read(folder / "manifest.sha256", 65).decode("ascii")
    require(re.fullmatch(DIGEST + r"\n", pin))
    archive = read(folder / "evidence.pcpe", 32 * 1024 * 1024)
    data = dict(context(), schema="pgchangeproof.delivery/2", pg=pg, controls=controls(), signed=signed,
                manifest_sha256=pin.strip(), archive_sha256=sha(archive),
                policy_sha256=sha(read(ROOT / "ci/policy.json", 16384)))
    if signed:
        sig_raw = read(folder / "evidence.sig", 8192)
        sig_doc = json.loads(sig_raw)
        require(sig_doc.get("schema") == "pgchangeproof.signature/1"
                and sig_doc.get("algorithm") == "ed25519"
                and sig_doc.get("subject") == "evidence"
                and re.fullmatch(r"[0-9a-f]{16}", sig_doc.get("key_id", "")))
        data["signature_sha256"] = sha(sig_raw)
        data["signer_key_id"] = sig_doc["key_id"]
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode("ascii")


def seal(folder, pg):
    sign_key = os.environ.get("PCP_SIGN_KEY")
    signed = bool(sign_key)
    require_signing(signed)
    if signed:
        pin = read(folder / "manifest.sha256", 65).decode("ascii").strip()
        cmd = [os.environ["PCP_BIN"], "sign", "--key", sign_key,
               "--bundle", str(folder / "evidence.pcpe"), "--sha256", pin,
               "--out", str(folder / "evidence.sig")]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        require(res.returncode == 0)
    body = envelope(folder, pg, False, signed=signed)
    with (folder / "receipt.json").open("xb") as f:
        f.write(body)
    if signed:
        subprocess.run([os.environ["PCP_BIN"], "sign", "--key", sign_key,
                        "--file", folder/"receipt.json", "--out", folder/"receipt.sig"],
                       check=True, capture_output=True, timeout=30)
    with open(os.environ["GITHUB_OUTPUT"], "ab") as out:
        out.write(("seal=" + sha(body) + "\n").encode("ascii"))


def admit(folder, plan):
    pubkey = os.environ.get("PCP_SIGN_PUBKEY")
    signed = bool(pubkey)
    args = [os.environ["PCP_BIN"], "gate", "--plan", str(plan), "--policy", str(ROOT / "ci/policy.json")]
    require_signing(signed)
    args.extend(controls())
    receipts = []
    majors = ("16", "17", "18") if "--require-pg18" in args else ("16", "17")
    if signed:
        args.append("--require-single-signer")
    require(not folder.is_symlink() and {x.name for x in folder.iterdir()} == {"pg"+pg for pg in majors})
    for pg in majors:
        source = folder / ("pg" + pg)
        body = envelope(source, pg, True, signed=signed)
        require(read(source / "receipt.json", 4096) == body)
        require(sha(body) == os.environ["SEAL" + pg])
        row = json.loads(body)
        if signed:
            proof = subprocess.run([args[0], "verify-file", "--pubkey", pubkey,
                                    "--file", source/"receipt.json", "--sig", source/"receipt.sig"],
                                   check=True, capture_output=True, timeout=30)
            require(json.loads(proof.stdout)["key_id"] == row["signer_key_id"])
        receipts.append(row)
        args.extend(["--pg" + pg, str(source / "evidence.pcpe"), "--pin" + pg, row["manifest_sha256"]])
        if signed:
            args.extend(["--sig" + pg, str(source / "evidence.sig")])
    if signed:
        args.extend(["--pubkey", pubkey])
    result = subprocess.run(args, stdout=subprocess.PIPE, timeout=60)
    report = json.loads(result.stdout)
    require(report["schema"] == "pgchangeproof.gate/1" and report["runtime"] == "docker")
    require([v["postgres"].split(".")[0] for v in report["versions"]] == list(majors))
    require(report["policy_sha256"] == receipts[0]["policy_sha256"])
    for version, receipt in zip(report["versions"], receipts):
        for key in ("manifest_sha256", "archive_sha256"):
            require(version[key] == receipt[key])
    if signed:
        require(report.get("signatures_verified") is True)
        require(all(r["signer_key_id"] == report.get("signer_key_id") for r in receipts))
    require(result.returncode == {"pass": 0, "fail": 1, "inconclusive": 3}[report["verdict"]])
    require(report["allow"] is (result.returncode == 0))
    report.update(context(), receipts=receipts, controls=controls(), receipt_signatures_verified=signed)
    return report, result.returncode


def publish(report, target):
    title = "ALLOW" if report["allow"] else "BLOCK"
    lines = ["## PgChangeProof · " + title, ""]
    if "versions" in report:
        lines += ["Candidate `" + report["commit"] + "`", "",
                  "| PostgreSQL | Recorded | Base policy | Effective |",
                  "|---|---|---|---|"]
        for row in report["versions"]:
            lines.append("| {postgres} | {original} | {reviewed} | {effective} |".format(**row))
        if any(row.get("analysis") for row in report["versions"]):
            lines += ["","| PostgreSQL | Risk / 100 | Plan changed | Catalog changes | Rollback |",
                      "|---|---:|---|---:|---|"]
            for row in report["versions"]:
                a=row["analysis"]
                lines.append(f'| {row["postgres"]} | {a["risk"]["score"]} | {a["plan"].get("shape_changed","unknown")} | {len(a["drift"]["changes"])} | {a["rollback"]["state"]} |')
            controls=report["comparison"]
            lines.append(f'\nRisk ceiling {controls["max_risk"]}. Matching catalogs across versions {controls["catalog_equal"]}.')
        lines += ["", "Policy SHA-256 `" + report["policy_sha256"] + "`", ""]
        if report.get("signatures_verified"):
            lines += ["Ed25519 signer key ID `" + str(report.get("signer_key_id")) + "` (verified)", ""]
        for row in report["receipts"]:
            lines.append("- PG" + row["pg"] + " · archive `" + row["archive_sha256"] + "`")
    else:
        lines.append("Evidence is incomplete or invalid. Re-run all jobs.")
    if "trigger" in report:
        event = report["trigger"]
        label = "PR #" + str(event["change"]) if event["change"] else event["event"]
        lines.extend(["", f'Event {label} · attempt {report["attempt"]}',
                      f'Tested commit `{report["commit"]}` · source head `{event["head"]}`'])
    target.mkdir(mode=0o700)
    (target / "decision.json").write_bytes((json.dumps(report, indent=2) + "\n").encode("utf-8"))
    lines.append("\nDecision SHA-256 `" + sha((target/"decision.json").read_bytes()) + "`")
    summary = "\n".join(lines) + "\n"
    (target / "summary.md").write_bytes(summary.encode("utf-8"))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "ab") as out:
        out.write(summary.encode("utf-8"))
    print("PgChangeProof", title, report["verdict"])


def main():
    op, folder, extra = sys.argv[1:4]
    if op == "seal":
        try:
            seal(Path(folder), extra)
        except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError):
            print("Artifact sealing failed", file=sys.stderr)
            return 3
        return 0
    require(op == "admit")
    try:
        report, status = admit(Path(folder), Path(extra))
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError):
        report = dict(schema="pgchangeproof.gate/1", allow=False, verdict="invalid")
        status = 3
    publish(report, Path(sys.argv[4]))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="ascii") as stream:
            print("allow=" + str(report["allow"]).lower(), file=stream)
            print("decision_sha256=" + sha((Path(sys.argv[4])/"decision.json").read_bytes()), file=stream)
    return status


if __name__ == "__main__":
    sys.exit(main())
