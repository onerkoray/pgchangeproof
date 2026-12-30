"""Verify reproducible release packaging, SHA256SUMS + Ed25519 signature, installer, ruleset, and workflows."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BIN = ROOT / ("target/release/pgchangeproof.exe" if os.name == "nt" else "target/release/pgchangeproof")
if not DEFAULT_BIN.is_file():
    DEFAULT_BIN = ROOT / ("bin/pgchangeproof.exe" if os.name == "nt" else "bin/pgchangeproof")
PCP = Path(os.environ.get("PCP_BIN", DEFAULT_BIN)).resolve()
PACKAGER = ROOT / "scripts/package_release.py"


class ReleaseTests(unittest.TestCase):
    def test_workflows_supply_chain_hardening(self):
        wfs = sorted((ROOT / ".github/workflows").glob("*.yml"))
        self.assertGreaterEqual(len(wfs), 3)
        for wf in wfs:
            txt = wf.read_text(encoding="utf-8")
            self.assertNotIn("pull_request_target", txt, f"{wf} uses pull_request_target")
            self.assertRegex(txt, r"(?m)^permissions:\s*\n\s+contents:\s*read\b", f"{wf} missing minimal contents: read")
            uses = re.findall(r"uses:\s*([^\s#]+)", txt)
            self.assertGreater(len(uses), 0, f"{wf} has no actions")
            for u in uses:
                self.assertRegex(u, r"@[0-9a-f]{40}$", f"{wf} has unpinned action: {u}")
            self.assertEqual(txt.count("actions/checkout@"), txt.count("persist-credentials: false"), f"{wf} checkout missing persist-credentials: false")

    def test_github_ruleset_schema(self):
        doc = json.loads((ROOT / "ci/github-ruleset.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["target"], "branch")
        self.assertEqual(doc["enforcement"], "disabled")
        rule_types = {r["type"] for r in doc["rules"]}
        for required in ("deletion", "non_fast_forward", "pull_request", "required_status_checks", "merge_queue"):
            self.assertIn(required, rule_types)
        rsc = next(r for r in doc["rules"] if r["type"] == "required_status_checks")
        contexts = [c["context"] for c in rsc["parameters"]["required_status_checks"]]
        self.assertEqual(contexts, ["PgChangeProof merge gate"])

    def test_package_sign_verify_and_install(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            sec = work / "rel.key"
            pub = work / "rel.pub"
            kg = subprocess.run([str(PCP), "keygen", "--secret", str(sec), "--public", str(pub), "--label", "rel-test"], capture_output=True, text=True)
            self.assertEqual(kg.returncode, 0, kg.stderr)
            kid = json.loads(kg.stdout)["key_id"]

            out1 = work / "rel1"
            out2 = work / "rel2"
            for out in (out1, out2):
                pr = subprocess.run(
                    [sys.executable, str(PACKAGER), "--binary", str(PCP), "--out-dir", str(out),
                     "--sign-key", str(sec), "--pubkey", str(pub)],
                    capture_output=True, text=True, timeout=60
                )
                self.assertEqual(pr.returncode, 0, pr.stderr + pr.stdout)

            m1 = json.loads((out1 / "release-manifest.json").read_text(encoding="utf-8"))
            m2 = json.loads((out2 / "release-manifest.json").read_text(encoding="utf-8"))
            self.assertTrue(m1["signed"])
            self.assertEqual(m1["signer_key_id"], kid)
            # Reproducible archive and SHA256SUMS across separate builds.
            self.assertEqual(m1["archive_sha256"], m2["archive_sha256"])
            self.assertEqual(m1["sha256sums_sha256"], m2["sha256sums_sha256"])

            # Verify installer on current platform.
            prefix = work / "installed"
            if os.name == "nt":
                inst = subprocess.run(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts/install.ps1"),
                     "-From", str(out1), "-Prefix", str(prefix), "-PubKey", str(pub), "-Verifier", str(PCP)],
                    capture_output=True, text=True, timeout=30
                )
                self.assertEqual(inst.returncode, 0, inst.stderr + inst.stdout)
                self.assertTrue((prefix / "pgchangeproof.exe").is_file())
            else:
                inst = subprocess.run(
                    ["sh", str(ROOT / "scripts/install.sh"), "--from", str(out1), "--prefix", str(prefix),
                     "--pubkey", str(pub), "--verifier", str(PCP)],
                    capture_output=True, text=True, timeout=30
                )
                self.assertEqual(inst.returncode, 0, inst.stderr + inst.stdout)
                self.assertTrue((prefix / "pgchangeproof").is_file())

            # Tampered archive must be rejected by installer.
            arc = out1 / m1["archive"]
            arc.write_bytes(arc.read_bytes() + b"!")
            if os.name == "nt":
                bad = subprocess.run(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts/install.ps1"),
                     "-From", str(out1), "-Prefix", str(work / "bad"), "-PubKey", str(pub), "-Verifier", str(PCP)],
                    capture_output=True, text=True, timeout=30
                )
            else:
                bad = subprocess.run(
                    ["sh", str(ROOT / "scripts/install.sh"), "--from", str(out1), "--prefix", str(work / "bad"),
                     "--pubkey", str(pub), "--verifier", str(PCP)],
                    capture_output=True, text=True, timeout=30
                )
            self.assertNotEqual(bad.returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
