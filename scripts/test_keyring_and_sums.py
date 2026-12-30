"""Test multi-key Ed25519 keyring rotation/revocation and native Rust `verify-sums` command."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BIN = ROOT / ("target/release/pgchangeproof.exe" if os.name == "nt" else "target/release/pgchangeproof")
if not DEFAULT_BIN.is_file():
    DEFAULT_BIN = ROOT / ("bin/pgchangeproof.exe" if os.name == "nt" else "bin/pgchangeproof")
PCP = Path(os.environ.get("PCP_BIN", DEFAULT_BIN)).resolve()
STORE = ROOT / "ci-recordings"
CI = ROOT / "ci"


def call(*args):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=40)


class KeyringAndSumsTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)

    def keypair(self, name):
        sec = self.tmp / f"{name}.key"
        pub = self.tmp / f"{name}.pub"
        r = call(PCP, "keygen", "--secret", sec, "--public", pub, "--label", f"lab-{name}")
        self.assertEqual(r.returncode, 0, r.stderr)
        return sec, pub, json.loads(r.stdout)["key_id"]

    def stage_safe(self):
        cand = self.tmp / "candidate"
        (cand / "changes").mkdir(parents=True)
        for idx, name in enumerate(["backfill.sql", "require.sql"], 1):
            shutil.copyfile(ROOT / "examples/ledger" / name, cand / "changes" / f"{idx:03d}_{name}")
        plan = self.tmp / "staged/plan.json"
        r = call(sys.executable, "-I", CI / "stage.py", cand, plan.parent)
        self.assertEqual(r.returncode, 0, r.stderr)
        return plan

    def test_keyring_zero_downtime_rotation_and_revocation(self):
        plan = self.stage_safe()
        sec1, pub1, kid1 = self.keypair("old")
        sec2, pub2, kid2 = self.keypair("new")

        # Sign PG16 with old key, PG17 with new key
        sigs = {}
        pins = {}
        arcs = {}
        for pg, sec in [("16", sec1), ("17", sec2)]:
            rec = STORE / f"docker{pg}/safe"
            arcs[pg] = rec / "evidence.pcpe"
            pins[pg] = (rec / "manifest.sha256").read_text(encoding="utf-8").strip()
            sigs[pg] = self.tmp / f"pg{pg}.sig"
            r = call(PCP, "sign", "--key", sec, "--bundle", arcs[pg], "--sha256", pins[pg], "--out", sigs[pg])
            self.assertEqual(r.returncode, 0, r.stderr)

        # Dual-active keyring allows mixed old+new pair during rotation
        kr_active = self.tmp / "active.keyring.json"
        kr_res = call(PCP, "keyring", "--out", kr_active, "--add", pub1, "--add", pub2)
        self.assertEqual(kr_res.returncode, 0, kr_res.stderr)
        kdoc = json.loads(kr_res.stdout)
        self.assertEqual((kdoc["keys_total"], kdoc["keys_active"]), (2, 2))

        gate_ok = call(
            PCP, "gate", "--plan", plan, "--policy", CI / "policy.json",
            "--pg16", arcs["16"], "--pin16", pins["16"], "--sig16", sigs["16"],
            "--pg17", arcs["17"], "--pin17", pins["17"], "--sig17", sigs["17"],
            "--pubkey", kr_active,
        )
        self.assertEqual(gate_ok.returncode, 0, gate_ok.stderr)
        gdoc = json.loads(gate_ok.stdout)
        self.assertTrue(gdoc["allow"])
        self.assertTrue(gdoc["signatures_verified"])
        self.assertEqual([v["signer_key_id"] for v in gdoc["versions"]], [kid1, kid2])

        # Revoke old key -> old signature fails closed (CLI 3), new signature passes
        kr_rev = self.tmp / "rotated.keyring.json"
        rr = call(PCP, "keyring", "--out", kr_rev, "--add", pub1, "--add", pub2, "--revoke", kid1)
        self.assertEqual(rr.returncode, 0, rr.stderr)
        self.assertEqual(json.loads(rr.stdout)["keys_active"], 1)

        self.assertEqual(
            call(PCP, "verify", "--bundle", arcs["16"], "--sha256", pins["16"], "--sig", sigs["16"], "--pubkey", kr_rev).returncode,
            3,
        )
        self.assertEqual(
            call(PCP, "verify", "--bundle", arcs["17"], "--sha256", pins["17"], "--sig", sigs["17"], "--pubkey", kr_rev).returncode,
            0,
        )

    def test_verify_sums_valid_and_tamper_cases(self):
        sec, pub, kid = self.keypair("sums")
        kr = self.tmp / "kr.json"
        self.assertEqual(call(PCP, "keyring", "--out", kr, "--add", pub).returncode, 0)

        bundle_dir = self.tmp / "pkg"
        (bundle_dir / "sub").mkdir(parents=True)
        (bundle_dir / "a.txt").write_bytes(b"alpha\n")
        (bundle_dir / "sub/b.bin").write_bytes(b"\x00\x01\x02beta")
        rels = ["a.txt", "sub/b.bin"]
        sums_lines = [f"{hashlib.sha256((bundle_dir / r).read_bytes()).hexdigest()}  {r}" for r in rels]
        sums = bundle_dir / "SHA256SUMS"
        sums.write_bytes(("\n".join(sums_lines) + "\n").encode("utf-8"))
        sig = bundle_dir / "SHA256SUMS.sig"
        self.assertEqual(call(PCP, "sign", "--key", sec, "--file", sums, "--out", sig).returncode, 0)

        # Valid signed manifest passes
        ok = call(PCP, "verify-sums", "--sums", sums, "--sig", sig, "--pubkey", kr)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        doc = json.loads(ok.stdout)
        self.assertEqual(doc["schema"], "pgchangeproof.verify-sums/1")
        self.assertEqual(doc["files_verified"], 2)
        self.assertTrue(doc["signature_verified"])
        self.assertEqual(doc["signer_key_id"], kid)

        # Single-byte modification fails closed (CLI 3)
        (bundle_dir / "sub/b.bin").write_bytes(b"\x00\x01\x02betb")
        self.assertEqual(call(PCP, "verify-sums", "--sums", sums, "--sig", sig, "--pubkey", kr).returncode, 3)

        # Missing file fails closed (CLI 3)
        (bundle_dir / "sub/b.bin").unlink()
        self.assertEqual(call(PCP, "verify-sums", "--sums", sums).returncode, 3)

        # Unsorted manifest fails closed (CLI 3)
        bad_order = self.tmp / "SHA256SUMS.order"
        bad_order.write_bytes(("\n".join(reversed(sums_lines)) + "\n").encode("utf-8"))
        self.assertEqual(call(PCP, "verify-sums", "--sums", bad_order, "--root", bundle_dir).returncode, 3)

        # Path traversal fails closed (CLI 3)
        trav = self.tmp / "SHA256SUMS.trav"
        trav.write_bytes((("0" * 64) + "  ../outside.txt\n").encode("utf-8"))
        self.assertEqual(call(PCP, "verify-sums", "--sums", trav, "--root", bundle_dir).returncode, 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
