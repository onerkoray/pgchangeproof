"""Test suite for the read-only `pgchangeproof inspect` CLI subcommand."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BIN = ROOT / ("target/release/pgchangeproof.exe" if os.name == "nt" else "target/release/pgchangeproof")
if not DEFAULT_BIN.is_file():
    DEFAULT_BIN = ROOT / ("bin/pgchangeproof.exe" if os.name == "nt" else "bin/pgchangeproof")
PCP = Path(os.environ.get("PCP_BIN", DEFAULT_BIN)).resolve()
STORE = ROOT / "ci-recordings"
SIG_STORE = STORE / "signatures"
DEMO_PUB = ROOT / "keys/demo-ci.pub"


def call(*args):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=40)


class InspectTests(unittest.TestCase):
    def test_inspect_signed_ci_archives(self):
        for case, expected_verdict in [("safe", "pass"), ("partial", "fail"), ("small", "inconclusive")]:
            with self.subTest(case=case):
                rec = STORE / "docker16" / case
                arc = rec / "evidence.pcpe"
                pin = (rec / "manifest.sha256").read_text(encoding="utf-8").strip()
                sig = SIG_STORE / "docker16" / case / "evidence.sig"
                res = call(PCP, "inspect", "--bundle", arc, "--sha256", pin, "--sig", sig, "--pubkey", DEMO_PUB)
                self.assertEqual(res.returncode, 0, res.stderr)
                doc = json.loads(res.stdout)
                self.assertEqual(doc["schema"], "pgchangeproof.inspect/1")
                self.assertEqual(doc["integrity"], "valid")
                self.assertTrue(doc["manifest_pinned"])
                self.assertTrue(doc["signature_verified"])
                self.assertEqual(doc["signer_key_id"], "5954792f0c356104")
                self.assertEqual(doc["recorded_verdict"], expected_verdict)
                self.assertIsNone(doc["reviewed_verdict"])
                if case == "partial":
                    self.assertIsNone(doc["metrics"]["post_p95_us"])
                else:
                    self.assertIsNotNone(doc["metrics"]["post_p95_us"])
                self.assertTrue(doc["docker"])
                for forbidden in ("postgres://", "SELECT ", "UPDATE public", "PASSWORD"):
                    self.assertNotIn(forbidden, res.stdout)

    def test_inspect_historical_m1_directory(self):
        pins = json.loads((ROOT / "evidence/pins.json").read_text(encoding="utf-8"))
        res = call(PCP, "inspect", "--bundle", ROOT / "evidence/safe", "--sha256", pins["safe"])
        self.assertEqual(res.returncode, 0, res.stderr)
        doc = json.loads(res.stdout)
        self.assertEqual(doc["engine"], "0.1.0-m1")
        self.assertEqual(doc["recorded_verdict"], "pass")
        self.assertFalse(doc["signature_verified"])
        self.assertIsNone(doc["metrics"]["journal_summary"])

    def test_inspect_with_policy_override(self):
        rec = STORE / "docker17/safe"
        pin = (rec / "manifest.sha256").read_text(encoding="utf-8").strip()
        res = call(
            PCP, "inspect", "--bundle", rec / "evidence.pcpe", "--sha256", pin,
            "--policy", ROOT / "ci/split-policy.json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        doc = json.loads(res.stdout)
        self.assertEqual(doc["recorded_verdict"], "pass")
        self.assertEqual(doc["reviewed_verdict"], "fail")
        self.assertIsInstance(doc["reviewed_checks"], list)

    def test_inspect_negative_cases(self):
        rec = STORE / "docker16/safe"
        arc = rec / "evidence.pcpe"
        pin = (rec / "manifest.sha256").read_text(encoding="utf-8").strip()
        # Wrong pin -> exit 3
        bad_pin = call(PCP, "inspect", "--bundle", arc, "--sha256", "0" * 64)
        self.assertEqual((bad_pin.returncode, bad_pin.stdout), (3, ""))
        # Wrong signature (PG17 sig on PG16 bundle) -> exit 3
        wrong_sig = call(
            PCP, "inspect", "--bundle", arc, "--sha256", pin,
            "--sig", SIG_STORE / "docker17/safe/evidence.sig", "--pubkey", DEMO_PUB,
        )
        self.assertEqual((wrong_sig.returncode, wrong_sig.stdout), (3, ""))
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # Tampered archive -> exit 3
            bad_arc = tmp / "bad.pcpe"
            bad_arc.write_bytes(arc.read_bytes() + b"!")
            tampered = call(PCP, "inspect", "--bundle", bad_arc, "--sha256", pin)
            self.assertEqual((tampered.returncode, tampered.stdout), (3, ""))
            # Invalid policy JSON -> exit 2
            bad_pol = tmp / "bad.json"
            bad_pol.write_text("{not valid json", encoding="utf-8")
            pol_err = call(PCP, "inspect", "--bundle", arc, "--sha256", pin, "--policy", bad_pol)
            self.assertEqual((pol_err.returncode, pol_err.stdout), (2, ""))
            # Profile mismatch policy (workload policy on migration-only bundle) -> exit 2
            prof_err = call(PCP, "inspect", "--bundle", arc, "--sha256", pin, "--policy", ROOT / "ci/workload-policy.json")
            self.assertEqual((prof_err.returncode, prof_err.stdout), (2, ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
