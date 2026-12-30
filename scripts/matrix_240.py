"""Offline policy replay. The trusted fixtures are independent of proposed SQL."""
import json
import sys
import tempfile
from pathlib import Path
from test_gate import ROOT, PCP, call
from matrix_120 import check, cli

STORE = ROOT / "qualification-recordings"
TRUST = ROOT / "keys/evidence-2.4.0.json"
MAJORS = ("16","17","18")


def stage(folder, case):
    result = call(sys.executable, "-I", ROOT/"ci/stage.py",
                  ROOT/"examples/qualification"/case, folder)
    check(result.returncode == 0, "fixture staging")
    return folder/"plan.json"


def gate(plan, case):
    args = ["gate","--plan",plan,"--policy",ROOT/"ci/policy.json","--require-pg18",
            "--require-current-engine","--max-risk","49","--require-schema-match",
            "--pubkey",TRUST,"--require-single-signer"]
    for pg in MAJORS:
        p = STORE/("docker"+pg)/case
        args += ["--pg"+pg,p/"evidence.pcpe","--pin"+pg,(p/"manifest.sha256").read_text().strip(),
                 "--sig"+pg,p/"evidence.sig"]
    return args


def replay(case):
    passed = case == "accepted"
    rc = 0 if passed else 1
    with tempfile.TemporaryDirectory() as td:
        plan = stage(Path(td)/"staged",case)
        result = cli(rc, *gate(plan,case))
        check(result["allow"] == passed and result["signatures_verified"], "admission")
        check(result["signer_key_id"] == json.loads(TRUST.with_suffix(".pub").read_bytes())["key_id"], "identity")
        details = []
        for pg, row in zip(MAJORS,result["versions"],strict=True):
            d = STORE/("docker"+pg)/case
            data = ["--bundle",d/"evidence.pcpe","--sha256",row["manifest_sha256"],
                    "--sig",d/"evidence.sig","--pubkey",TRUST]
            audit = cli(rc,"audit","--pg",pg,"--plan",plan,"--require-docker",*data)
            check(audit["input_match"] and audit["signature_verified"], "audit")
            doc = cli(0,"inspect",*data)
            j = doc["metrics"]["journal_summary"]
            check(doc["engine"] == "2.4.0" and doc["runtime"]["cleanup_confirmed"], "worker")
            check(j["committed"] == (2 if passed else 0), "commit count")
            check(j["sqlstate"] == (None if passed else "23502"), "SQLSTATE")
            check(j["outcome"] == ("committed" if passed else "rolled_back"), "outcome")
            details.append(dict(postgres=doc["postgres"], journal=j, risk=row["analysis"]["risk"]["score"],
                                effective=row["effective"], digest=row["archive_sha256"],
                                cleanup=True, signature_verified=True))
        return dict(case=case, exit=rc, verdict=result["verdict"], signer=result["signer_key_id"],
                    policy=result["policy_sha256"], input=result["input_sha256"], versions=details)


if __name__ == "__main__":
    for case in ("accepted","rejected"):
        print(json.dumps(replay(case),sort_keys=True))
