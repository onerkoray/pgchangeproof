"""Validate and replay a fresh three-major release rehearsal. Signing requires an explicit external key."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from test_gate import ROOT, PCP, CI, prepare, call


def cli(rc, *args):
    result = call(PCP, *args)
    if result.returncode != rc:
        raise ValueError(f"{args[0]} returned {result.returncode}, expected {rc}")
    return json.loads(result.stdout)


def check(condition):
    if not condition:
        raise ValueError("inconsistent rehearsal")


def replay(store, trust, private=None):
    with tempfile.TemporaryDirectory() as tmp:
        staged = prepare(Path(tmp))
        for runtime in ("native", "docker"):
            for case, plan, policy, expected in [
                    ("safe", staged, CI/"policy.json", 0),
                    ("partial", ROOT/"examples/ledger/partial.json", CI/"policy.json", 1),
                    ("small", ROOT/"examples/load/small.json", CI/"workload-policy.json", 3)]:
                gate = ["gate", "--require-pg18", "--plan", plan, "--policy", policy, "--pubkey", trust]
                if runtime == "native":
                    gate += ["--native-lab"]
                for pg in ("16", "17", "18"):
                    folder = store/(runtime+pg)/case
                    record = folder/"evidence.pcpe"
                    pin = (folder/"manifest.sha256").read_text().strip()
                    sig = folder/"evidence.sig"
                    data = ["--bundle", record, "--sha256", pin]
                    audit = ["audit", "--pg", pg, "--plan", plan, *data]
                    if runtime == "docker":
                        audit += ["--require-docker"]
                    if private:
                        check(cli(expected, *audit)["input_match"])
                        cli(0, "sign", "--key", private, *data, "--out", sig)
                    auth = ["--sig", sig, "--pubkey", trust]
                    check(cli(0,"verify",*data,*auth)["signature_verified"])
                    check(cli(expected,*audit,*auth)["signature_verified"])
                    info = cli(0,"inspect",*data,*auth)
                    check(info["engine"] == "1.1.0" and info["signature_verified"])
                    check(info["archive_sha256"] == hashlib.sha256(record.read_bytes()).hexdigest())
                    gate += ["--pg"+pg,record,"--pin"+pg,pin,"--sig"+pg,sig]
                code = 3 if expected == 0 and runtime == "native" else expected
                result = cli(code,*gate)
                check(result["signatures_verified"] and result["allow"] == (code == 0))
                check(len(result["versions"]) == 3)
                print(json.dumps(dict(runtime=runtime, case=case, exit=code, report=result), sort_keys=True))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", type=Path, default=ROOT/"validation")
    ap.add_argument("--trust", type=Path, default=ROOT/"keys/evidence-1.1.0.json")
    ap.add_argument("--sign-key", type=Path)
    args = ap.parse_args()
    replay(args.store, args.trust, args.sign_key)
